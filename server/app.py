"""FastAPI application with WebSocket endpoint for multiplayer Estonian Scrabble."""

import asyncio
import functools
import html
import json
import logging
import mimetypes
import os
import random
import time
from collections import Counter
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from fastapi import Depends, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.websockets import WebSocketState

from game.ai_player import Move, select_move
from game.constants import LETTER_DISTRIBUTION, RACK_SIZE
from game.domino import RACK
from game.form_card import FOREIGN_LETTERS, Offer, offers_for
from game.forms import FormIndex, FormIndexUnavailableError
from game.state import GameState
from game.word_validator import Refusal
from wordlist import make_wordlist

from . import limits, saved_games
from .admin import create_router
from .open_move import OpenMove
from .results import PATH_ENV as RESULTS_PATH_ENV
from .results import Results
from .room import Room, RoomManager, send
from .serialization import serialize_game_over, serialize_offer
from .text import encodable, one_line
from .word_log import PATH_ENV, WordLog

logger = logging.getLogger(__name__)


@functools.cache
def _shared_wordlist():
    """The word list of all games. Loading it takes seconds, and no game changes it."""
    return make_wordlist()


@functools.cache
def _shared_form_index() -> FormIndex:
    """Of which words a form can be: for the card of the form game, and for whoever asks."""
    return FormIndex.load()


def _playable_kinds() -> List[str]:
    """The kinds of games that this server can start; Vormimäng needs the index of forms."""
    try:
        _shared_form_index()
    except FormIndexUnavailableError:
        return [kind for kind in _KINDS if kind != "forms"]
    return list(_KINDS)


def _forms_of(word: str) -> List[Dict[str, str]]:
    """The readings of a played word. Without the index the page links to Sõnaveeb only."""
    try:
        return [reading._asdict() for reading in _shared_form_index().readings_of(word)]
    except FormIndexUnavailableError:
        return []


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    """Load the word list before the first player comes, or fail to start at all.

    Without the index of forms only the form game and the explanations of the
    words are missing, so the server starts, and whoever asks for that game
    reads that it cannot be played.
    """
    _shared_wordlist()
    try:
        _shared_form_index()
    except FormIndexUnavailableError as e:
        logger.warning("No form games and no forms of words: %s", e)
    _read_games()
    yield
    _write_games()  # each connection is closed by now, so all rooms are empty


def _write_games():
    saved_games.write(_GAMES_FILE, room_manager.rooms.values())


def _read_games():
    """Take over the rooms of the server before. They are empty, and their time goes on."""
    for room in saved_games.read(_GAMES_FILE, _new_game):
        # Without that time, one room would cost all the others their games
        left = _seconds_when_empty(room) - (time.time() - (room.empty_since or time.time()))
        if left <= 0:
            continue
        room_manager.rooms[room.code] = room
        room.schedule_removal(left, _remover(room), since=room.empty_since)
        if not room.started:
            room.host_lost_at = _now()
            asyncio.ensure_future(_replace_lost_host(room, after=_HOST_AWAY_SECONDS))


# Without the pages on which FastAPI describes a server: nobody needs them here
app = FastAPI(lifespan=_lifespan, docs_url=None, redoc_url=None, openapi_url=None)
room_manager = RoomManager()
word_log = WordLog(os.environ.get(PATH_ENV) or None)
results = Results(os.environ.get(RESULTS_PATH_ENV) or None)
# Where the games wait during a restart; without a path a restart ends them
_GAMES_FILE = os.environ.get(saved_games.PATH_ENV) or None
# How many connections each address has now (see server/limits.py)
_connections: Counter[str] = Counter()
# After a restart of the server, each open page asks once for a room that is gone
_guesses = limits.Allowance(limits.WRONG_CODES_PER_MINUTE / 60, limits.CONNECTIONS_PER_ADDRESS)
_words_to_log = limits.Allowance(limits.WORDS_PER_DAY / 86400, limits.WORDS_PER_DAY)
_results_to_add = limits.Allowance(limits.RESULTS_PER_DAY / 86400, limits.RESULTS_PER_DAY)
_now = time.monotonic
# The searches of all computers share one thread of Python with the players, so
# they take turns. More at a time would only make everybody slower.
_search_turn = asyncio.Lock()

# Letters a blank tile may be designated as (everything except the blank itself)
_VALID_LETTERS = frozenset(k for k in LETTER_DISTRIBUTION if k != "_")
_MAX_NAME_LENGTH = 20
_MAX_CHAT_LENGTH = 200

# The kinds of games: Tavaline, Vormimäng (game/form_card.py) and Doomino (game/domino.py)
_KINDS = ("classic", "forms", "domino")

# Allowed per-turn time limits in seconds (issue #38); anything else → untimed
_TURN_TIME_LIMITS = frozenset({60, 120, 300})

# Allowed chess-clock budgets in seconds per player (issue #39). A game of two
# takes 13 to 21 turns of each player, so 5 minutes are only for fast players;
# 25 are the usual time of a tournament.
_GAME_TIME_LIMITS = frozenset({300, 600, 900, 1500})

# How long a room without a connected player is kept. A reload takes a second,
# but phones also drop the connection while the player is in another app, and
# the first page offers the way back to a game that was closed in the morning.
_EMPTY_GAME_SECONDS = 6 * 60 * 60
_EMPTY_WAITING_SECONDS = 10 * 60  # also for a finished game, where only another game can follow
# So long the seat of a host waits who lost the connection while others are there
_HOST_AWAY_SECONDS = 3 * 60
# How long the game waits for a player whose move is challenged
_ANSWER_SECONDS = 60

# What a player reads when the server refuses something. The texts are short,
# because most of them are seen for a few seconds in a small box.
_ERR_GAME_RUNNING = (
    "See mäng juba käib, uued mängijad enam liituda ei saa. "
    "Kui oled üks mängijatest, pane mäng kinni seal, kus see praegu lahti on, ja proovi uuesti."
)
# Above the names of the players who are away; each is a button
_ERR_GAME_RUNNING_WHO = (
    "See mäng juba käib, uued mängijad enam liituda ei saa. "
    "Kui oled üks mängijatest, vajuta oma nimele."
)
_ERR_ROOM_FULL = "See tuba on juba täis, aga võid ise luua uue mängu."

# Sent when an action is blocked pending every player's force-play acknowledgement
_ERR_AWAITING_FORCE_ACKS = (
    "Oota, kuni kõik mängijad on programmi arvates lubamatu sõna heaks kiitnud"
)
_ERR_AWAITING_ANSWER = "Oota, kuni käigu teinud mängija on vastanud"
_ERR_NO_GAME = "Mäng praegu ei käi"
_ERR_NOT_YOUR_TURN = "Praegu ei ole sinu käik"
_ERR_ALREADY_STARTED = "Mäng juba käib"
_ERR_HOST_STARTS = "Mängu saab alustada ainult mängujuht"
_ERR_TOO_FEW_PLAYERS = "Alustada saab, kui mängijaid on vähemalt kaks"
_ERR_HOST_ADDS_AI = "Arvutivastase saab lisada ainult mängujuht"
_ERR_SEATS_TAKEN = "Tuba on täis, neli mängijat on juba koos"
_ERR_SQUARE_TAKEN = "Sellele ruudule ei saa tähte panna"
_ERR_NOTHING_TO_REMOVE = "Sellelt ruudult ei ole midagi tagasi võtta"
_ERR_NO_FORMS = "Vormimäng praegu ei tööta, aga tavalist mängu saad mängida"
_ERR_SUPPLY = "Ühe käiguga saad laua kõrvalt võtta ainult ühe võõrtähe"
_ERR_PAIR_ROOM = "Klots ei mahu siia: teise tähe jaoks ei ole vaba ruutu"
_ERR_NO_HINTS = "Selles mängus ei saa vihjeid küsida"
_ERR_NO_TILES_PLACED = "Pane kõigepealt tähed lauale"
_ERR_BAG_TOO_EMPTY = "Kotis on vahetamiseks liiga vähe tähti"
_ERR_BAG_LACKS_SORT = "Neid klotse ei saa vahetada: kotis on sama liiki klotse liiga vähe"
_ERR_NO_BLANK_THERE = "Sellel ruudul ei ole tühja klotsi"
_ERR_NOT_CHALLENGEABLE = "Viimast käiku ei saa vaidlustada"
_ERR_NOT_IN_ROOM = "Sa ei mängi selles mängus kaasa"
_ERR_AUTHOR_AWAY = (
    "Seda käiku ei saa praegu vaidlustada, sest käigu teinud mängija ühendus on katkenud"
)
_ERR_OWN_MOVE = "Oma käiku ei saa vaidlustada"
_ERR_CHALLENGE_PENDING = "See käik on juba vaidlustatud"
_ERR_CHALLENGE_OVER = "See vaidlus on juba lõppenud"
_ERR_RESULT_NOT_ADDED = "Tulemust ei õnnestunud tabelisse lisada."
_ERR_NOT_CHALLENGED = "Vastata saab ainult see, kelle käik vaidlustati"
_ERR_TOO_MANY_GAMES = "Praegu on korraga liiga palju mänge. Proovi mõne minuti pärast uuesti."
_ERR_TOO_MANY_CODES = "Valesid mängukoode on tulnud liiga palju. Oota minut ja proovi uuesti."
_ERR_TOO_MANY_CONNECTIONS = (
    "Sinu võrgust on mänguga liiga palju ühendusi. Sulge mõni mänguaken ja proovi uuesti."
)
_ERR_NO_ROOM = "Loo kõigepealt mäng või liitu mõne mänguga"
_ERR_NOBODY_TO_APPROVE = "Mängus ei ole teisi inimesi, kes saaksid selle sõna heaks kiita"
# The player did nothing wrong: the page sent something that the server cannot read
_ERR_BAD_REQUEST = "Programmis tekkis viga. Laadi leht uuesti."

# A player more than 10 minutes into chess-clock overtime gets auto-passed
_MAX_OVERTIME = 600


# What the browser may do on our pages: load scripts, styles, pictures and fonts
# only from this server, and never show the page inside another one. The
# addresses ws: and wss: stand here because older browsers do not count them to
# 'self'.
_FOR_THE_BROWSER = {
    "Content-Security-Policy": (
        "default-src 'self'; connect-src 'self' ws: wss:; object-src 'none'; "
        "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
}


@app.middleware("http")
async def protect_pages(request, call_next):
    """Tell the browser with every answer what our pages do not need."""
    response = await call_next(request)
    response.headers.update(_FOR_THE_BROWSER)
    return response


@app.middleware("http")
async def revalidate_static_assets(request, call_next):
    """Make browsers revalidate JS/CSS/HTML on every load (ETag 304s).

    Without this, players kept running stale cached clients after every
    deploy until a manual hard refresh.
    """
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.endswith((".js", ".css", ".html")):
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.get("/health")
async def health_check():
    """Health check endpoint for deployment platforms."""
    return {"status": "ok"}


_WEB_DIR = Path(__file__).resolve().parent.parent / "web"


def _register_types():
    """Name the types that a slim system does not list, for the files of the page."""
    mimetypes.add_type("image/webp", ".webp")
    mimetypes.add_type("font/woff2", ".woff2")


_register_types()


def _settings_of(room: Room) -> Dict[str, Any]:
    """What whoever joins wants to know before the game begins."""
    return {
        "turn_time_limit": room.turn_time_limit,
        "game_time_limit": room.game_time_limit,
        "hints": room.hints,
    }


@app.get("/lobby")
async def public_lobby():
    """List public rooms waiting for players, and the kinds of games on offer."""
    rooms = []
    shown = Counter()  # for each address
    for room in room_manager.rooms.values():
        if (
            room.public
            and not room.started
            and 0 < room.player_count < 4  # between two games perhaps nobody has a seat
            and room.players[0]["ws"] is not None  # only the host can start the game
            and (room.address is None or shown[room.address] < limits.PUBLIC_PER_ADDRESS)
        ):
            shown[room.address] += 1
            rooms.append(
                {
                    "code": room.code,
                    "host": room.players[0]["name"],
                    "players": room.player_count,
                    "kind": room.kind,
                    **_settings_of(room),
                }
            )
    return {"rooms": rooms, "kinds": _playable_kinds()}


async def _small_json(request: Request) -> Dict[str, Any]:
    """The JSON object of a request, read only as far as a page of the game could send."""
    body = b""
    async for part in request.stream():
        body += part
        if len(body) > limits.MAX_BODY:
            raise HTTPException(413)
    try:
        data = json.loads(body)
    except (ValueError, RecursionError) as e:
        raise HTTPException(400) from e
    if not isinstance(data, dict):
        raise HTTPException(400)
    return data


@app.post("/seat")
async def seat_status(data: Dict[str, Any] = Depends(_small_json)):
    """Whether a player who kept the token of a seat can go on with that game.

    The token comes in the body and not in the address, so that it does not
    get into the logs.
    """
    code = data.get("room_code")
    token = data.get("seat_token")
    room = room_manager.get_room(code) if isinstance(code, str) else None
    seat = room.seat_of(token) if room is not None else None
    if seat is None and room is not None and room.may_return(token):
        return {"open": True, "started": False, "others": [p["name"] for p in room.players]}
    if seat is None or (room.game is not None and room.game.game_over):
        return {"open": False, "started": False, "others": []}
    # In a waiting room a second page often belongs to a second player
    is_open = room.started or room.players[seat]["ws"] is None
    others = [p["name"] for i, p in enumerate(room.players) if i != seat]
    return {"open": is_open, "started": room.started, "others": others if is_open else []}


@app.get("/results")
async def best_results():
    """The tables of the best results; empty as long as nobody has added one."""
    return {"tables": results.tables()}


@app.get("/stats")
async def server_stats():
    """Live server metrics derived from active rooms."""
    rooms_list = []
    players_total = 0
    rooms_waiting = 0
    rooms_playing = 0

    for room in room_manager.rooms.values():
        status = "waiting"
        if room.is_finished:
            status = "over"
        elif room.started:
            status = "playing"
        rooms_playing += status == "playing"
        rooms_waiting += status == "waiting"
        players_total += room.connected_count
        rooms_list.append(
            {
                "players": room.player_count,
                "connected": room.connected_count,
                "status": status,
            }
        )

    return {
        "rooms_total": len(rooms_list),
        "rooms_waiting": rooms_waiting,
        "rooms_playing": rooms_playing,
        "players_connected": players_total,
        "rooms": rooms_list,
    }


app.include_router(
    create_router(
        room_manager, word_log, results, lambda word: _shared_wordlist().is_valid_word(word)
    )
)

# Where the public finds the game, such as https://example.org/scrabble/
_PUBLIC_URL_ENV = "SCRABBLE_PUBLIC_URL"


@app.api_route("/", methods=["GET", "HEAD"], response_class=HTMLResponse)
async def first_page():
    """The page of the game, with a full address for the picture of a shared link.

    The networks that show the picture ignore a relative address. The server
    stands behind a proxy and cannot know its own, so it has to be told.
    """
    page = (_WEB_DIR / "index.html").read_text(encoding="utf-8")
    public_url = os.environ.get(_PUBLIC_URL_ENV, "")
    if public_url:
        base = html.escape(public_url.rstrip("/"))
        page = page.replace('content="img/share.jpg', f'content="{base}/img/share.jpg')
    return HTMLResponse(page)


async def _announce(room: Room, text: str, about_move: bool = False):
    """Say something in the chat in the name of the game.

    *about_move* marks a message that repeats a move, which the client already
    shows in the list of moves.
    """
    await room.broadcast(
        {
            "type": "chat",
            "player_name": "Süsteem",
            "text": text,
            "system": True,
            "about_move": about_move,
        }
    )


async def _send_error(ws: WebSocket, message: str, code: Optional[str] = None, **details: Any):
    """Send an error message to a single client.

    *code* names the errors that the client reacts to by itself, so that it
    does not have to compare message texts. *details* is what it needs for that.
    """
    frame = {"type": "error", "message": message, **details}
    if code is not None:
        frame["code"] = code
    await send(ws, frame)


async def _send_bad_request(ws: WebSocket, detail: str):
    """Answer a request that the page should never have sent.

    The player gets a text that helps; *detail* is for whoever looks for the fault.
    """
    await send(ws, {"type": "error", "message": _ERR_BAD_REQUEST, "detail": detail})


def _get_int(data: Dict[str, Any], key: str) -> Optional[int]:
    """Return data[key] if it is a real int (bool excluded), else None."""
    value = data.get(key)
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


def _get_board_position(
    game: GameState, data: Dict[str, Any], row_key: str = "row", col_key: str = "col"
) -> Optional[tuple]:
    """Return a validated (row, col) from the payload, or None."""
    row = _get_int(data, row_key)
    col = _get_int(data, col_key)
    if row is None or col is None:
        return None
    if not (0 <= row < game.board_size and 0 <= col < game.board_size):
        return None
    return row, col


def _clean_player_name(data: Dict[str, Any], default: str) -> Optional[str]:
    """Return a validated, length-capped player name, or None if malformed."""
    name = data.get("player_name", default)
    if not isinstance(name, str):
        return None
    # Cut twice: nobody needs the rest of a very long text cleaned
    return one_line(name[: 10 * _MAX_NAME_LENGTH])[:_MAX_NAME_LENGTH].strip() or default


def _arm_turn_timer(room: Room):
    """(Re)start the turn timing for the current player, if applicable.

    Handles both timing modes: the per-turn timer (#38, timeout =
    auto-pass) and the chess clock (#39, time may run into penalized
    overtime; the auto-pass only fires as an anti-stall backstop once
    a player is more than _MAX_OVERTIME into overtime).

    No timer ends the turn of a computer: it moves in seconds and cannot
    stall. Its chess clock runs all the same, as at a real table. Nothing runs
    while the last move waits for an answer, or while nobody is connected;
    otherwise the auto-pass would play the game to its end.
    """
    if room.game_waits:
        room.hold_turn_timer()
        room.stop_clock()
        return
    room.cancel_turn_timer()
    game = room.game
    if game is None or game.game_over or room.connected_count == 0:
        room.stop_clock()
        return
    player_idx = game.current_player_idx
    if room.game_time_limit:
        room.start_clock(player_idx)
    if player_idx in room.ai_players:
        return

    wait = room.seconds_until_start()
    if room.game_time_limit:
        backstop = max(0.0, room.clock_remaining[player_idx] + _MAX_OVERTIME) + wait
        room._turn_timer_task = asyncio.ensure_future(_turn_timeout(room, player_idx, backstop))
    elif room.turn_time_limit:
        seconds = room.take_turn_time() + wait
        room._turn_deadline = time.monotonic() + seconds
        room._turn_timer_task = asyncio.ensure_future(_turn_timeout(room, player_idx, seconds))


async def _turn_timeout(room: Room, player_idx: int, limit: float):
    """Auto-pass the player's turn when their time runs out."""
    try:
        await asyncio.sleep(limit)
    except asyncio.CancelledError:
        return
    room._turn_timer_task = None
    room._turn_deadline = None

    game = room.game
    if game is None or game.game_over or game.current_player_idx != player_idx:
        return

    await _pass(room, "Aeg sai otsa — {} jättis käigu vahele.", timeout=True)


async def _offer_results(room: Room):
    """Ask each person whether their result may stand among the best ones.

    The result waits with the person and not in the game, which ends when somebody
    wants to play again. Who took a hint has a move of the strong computer in the
    score, and that would be a table of who asked most often.
    """
    scores = serialize_game_over(room.game, room.time_penalties())["scores"]
    for i in sorted(room.people):
        person = room.players[i]
        person.pop("result", None)
        took_hint = any(m.get("hint") and m.get("seat") == i for m in room.move_history)
        if took_hint or scores[i]["final_score"] <= 0:
            continue
        levels = [room.players[j].get("difficulty") for j in room.ai_players]
        person["result"] = {
            "kind": room.kind,
            "players": room.player_count,
            "score": scores[i]["final_score"],
            "against": {
                "people": len(room.people) - 1,
                "easy": levels.count("easy"),
                "strong": len(levels) - levels.count("easy"),
            },
        }
        await _offer_result(person)


async def _offer_result(person: Dict[str, Any]):
    """Offer the place in the table, if this person has a result that is good enough."""
    result = person.get("result")
    place = results.place_of(result) if result else None
    if place is not None and person["ws"] is not None:
        offer = {"type": "result_offer", "place": place, "players": result["players"]}
        await send(person["ws"], offer)


async def _handle_add_result(ws: WebSocket, room: Room, data: Dict[str, Any]):
    """The player wants the result in the table, under the name that they gave now."""
    name = _clean_player_name(data, "")
    person = next((p for p in room.players + room.viewers if p["ws"] is ws), None)
    if not name or person is None or "result" not in person:
        await _send_bad_request(ws, "No result to add, or no name")
        return
    address = limits.address_of(_host_of(ws))
    place = None
    if not _results_to_add.is_used_up(address, _now()):
        place = results.add(person["result"], name)
    if place is None:  # better ones came meanwhile, or the file cannot be written
        await _send_error(ws, _ERR_RESULT_NOT_ADDED, code="result_not_added")
        return
    _results_to_add.count(address, _now())
    del person["result"]
    await send(ws, {"type": "result_added", "place": place})


async def _go_on(room: Room):
    """What follows every change of the turn: the result, or the next player's time and state."""
    if room.game.game_over:
        await room.broadcast_game_over()
        await _offer_results(room)
        return
    _arm_turn_timer(room)
    await room.broadcast_game_state()
    await _maybe_run_ai_turn(room)


async def _pass(room: Room, text: str = "{} jättis käigu vahele.", **mark: Any):
    """The current player lays no word. *text* tells so in the chat, *mark* in the history."""
    game = room.game
    player_name = game.current_player.name
    move = {"action": "pass", "player_name": player_name, "seat": game.current_player_idx, **mark}
    given_up = _settle_last_move(room)
    game.next_player()
    room.record_move(move)
    await _tell_given_up(room, given_up)
    await _announce(room, text.format(player_name), about_move=True)
    await _go_on(room)


async def _maybe_run_ai_turn(room: Room):
    """If the current player is an AI, schedule their turn execution.

    Not while the last move waits for an answer: the AI's move would close the
    question for good. Whatever answers it calls this again. Not in a room
    without people either: the first one who returns calls this.
    """
    game = room.game
    if game is None or game.game_over or room.game_waits or room.connected_count == 0:
        return
    player_idx = game.current_player_idx
    if player_idx not in room.ai_players:
        return
    # Fire-and-forget so we don't block the caller
    asyncio.ensure_future(_execute_ai_turn(room))


def _score_text(move: Dict[str, Any]) -> str:
    """The sum of a move for the chat."""
    parts = [f"{w['word'].upper()}: {w['score']}" for w in move["words"]]
    if move["bonus"]:
        parts.append(f"{move['bonus']} lisapunkti")
    if move["claim"]:
        parts.append(f"vormikaart: {_points_of(move['claim'])}")
    return f"{' + '.join(parts)} = {move['total_score']} p."


def _points_of(claim: Optional[Dict[str, Any]]) -> int:
    return claim["points"] if claim else 0


def _describe_move(game: GameState, force: bool, claim: Optional[Offer]) -> Dict[str, Any]:
    """What the history says about the tiles on the board, before the commit clears them."""
    scored = game.force_calculate_turn_score() if force else game.calculate_turn_score()
    of_claim = serialize_offer(game, claim) if claim else None
    return {
        "action": "word",
        "player_name": game.current_player.name,
        "seat": game.current_player_idx,
        "words": [
            {"word": word, "score": score, "forms": _forms_of(word)} for word, score in scored
        ],
        "bonus": game.turn_bonus,
        "claim": of_claim,
        "total_score": sum(score for _, score in scored) + game.turn_bonus + _points_of(of_claim),
        "tiles": [{"row": row, "col": col} for row, col in game.current_turn_tiles],
        "forced": force,
    }


async def _choose_move(
    room: Room, difficulty: str, wanted: Callable[[], bool], max_blanks: Optional[int] = None
) -> Optional[Move]:
    """Search a move for the current player in a thread, so that other games go on.

    With *max_blanks* the move uses at most so many blank tiles. It never
    forms a word that a player has challenged in this game.

    The search waits for its turn, and then asks *wanted* whether anybody still
    needs the move. The caller has to ask that too, before it uses the move.
    """
    async with _search_turn:
        return await _run_search(room, difficulty, max_blanks) if wanted() else None


async def _run_search(room: Room, difficulty: str, max_blanks: Optional[int]) -> Optional[Move]:
    """The search itself. game.wordlist.strict is resolved in the thread too: its first
    access may load the strict dictionary, which takes seconds.
    """
    game = room.game
    avoid = frozenset(room.challenged_words)
    board = [row[:] for row in game.board]
    rack = list(game.current_player.rack)
    if max_blanks is not None:
        letters = [tile for tile in rack if tile != "_"]
        rack = letters + ["_"] * min(max_blanks, len(rack) - len(letters))
    first_move = game.first_move
    supply = tuple(game.supply)
    taken = frozenset(game.form_card)

    def claim_points(words: Sequence[str]) -> int:
        return max((offer.points for offer in offers_for(words, taken, game.form_index)), default=0)

    return await asyncio.get_running_loop().run_in_executor(
        None,
        lambda: select_move(
            board,
            rack,
            game.wordlist.strict,
            first_move,
            difficulty,
            avoid,
            supply,
            claim_points if game.form_index is not None else None,
        ),
    )


def _lay_tiles(game: GameState, move: Move):
    """Put the move's tiles on the board as tiles of this turn."""
    game.lay_move(move)
    game.validate_current_placement()


async def _execute_ai_turn(room: Room):
    """Execute the AI player's turn in a thread pool.

    The AI validates its candidate words against the STRICT dictionary
    (compounding disabled) — brute-force move generation finds compound
    seams a human never would (see issue #33).

    Against a single person its moves can be challenged, and the person
    decides. Among several people they cannot (#37): one of them could take
    every move from the computer.
    """
    game = room.game
    if game is None or game.game_over:
        return

    player_idx = game.current_player_idx
    if player_idx not in room.ai_players:
        return

    turn = len(room.move_history)

    def overtaken() -> bool:
        """Whether this turn is over or has to wait: a move before it was challenged."""
        return (
            room.game is not game
            or game.game_over
            or room.game_waits
            or room.connected_count == 0
            or game.current_player_idx != player_idx
            or len(room.move_history) != turn
        )

    # Small delay for natural feel
    await asyncio.sleep(1.5)
    if overtaken():
        return

    difficulty = room.players[player_idx].get("difficulty", "medium")

    # A search with two blanks takes ten times longer than with one, and all other
    # searches wait for it. So the second blank stays on the rack, unless the
    # computer would have to pass without it (docs/shortcomings.md).
    def wanted() -> bool:
        return not overtaken()

    move = await _choose_move(room, difficulty, wanted, max_blanks=1)
    if move is None and wanted() and game.current_player.rack.count("_") > 1:
        move = await _choose_move(room, difficulty, wanted)
    if overtaken():
        return

    player_name = game.players[player_idx].name

    if move is None:
        await _pass(room)
    else:
        room.settle_last_move()
        # Before the tiles are laid, or a move taken back would leave them on the board
        before = game.snapshot()
        _lay_tiles(game, move)
        claim = next(iter(game.form_offers()), None)
        described = _describe_move(game, force=False, claim=claim)

        # The new tiles are drawn at once: nobody sees the AI's rack, and the
        # snapshot puts them back into the bag.
        success = game.commit_turn(claim=claim.field if claim else None)
        if not success:
            # Shouldn't happen with AI-generated moves, but handle gracefully
            await _pass(room)
            return

        if room.one_human:
            room.open_move = OpenMove(player_idx, before)
        room.record_move({**described, "challengeable": room.one_human})

        # Post move to chat
        await _announce(room, f"{player_name}: {_score_text(described)}", about_move=True)

        await _go_on(room)


def _host_of(ws: WebSocket) -> Optional[str]:
    """The address of the page, as the web server in front of the game told it."""
    return ws.client.host if ws.client else None


async def _handle_create_room(ws: WebSocket, data: Dict[str, Any]) -> Optional[Room]:
    """Handle the ``create_room`` action and return the new Room."""
    player_name = _clean_player_name(data, "Player 1")
    if player_name is None:
        await _send_bad_request(ws, "Invalid player name")
        return None
    # A page that stayed open since the version before Doomino sends "form_game"
    kind = data.get("kind", "forms" if data.get("form_game") else "classic")
    if kind not in _KINDS:
        await _send_bad_request(ws, "Unknown kind of game")
        return None
    if kind == "forms":
        try:
            _shared_form_index()
        except FormIndexUnavailableError as e:
            logger.error("A player asked for a form game: %s", e)
            await _send_error(ws, _ERR_NO_FORMS)
            return None
    room = room_manager.create_room(limits.address_of(_host_of(ws)))
    if room is None:
        await _send_error(ws, _ERR_TOO_MANY_GAMES)
        return None
    room.kind = kind
    room.public = bool(data.get("public", False))
    room.hints = bool(data.get("hints", True))
    game_limit = data.get("game_time_limit")
    turn_limit = data.get("turn_time_limit")
    if (
        isinstance(game_limit, int)
        and not isinstance(game_limit, bool)
        and game_limit in _GAME_TIME_LIMITS
    ):
        room.game_time_limit = game_limit  # chess clock wins if both are sent
    elif (
        isinstance(turn_limit, int)
        and not isinstance(turn_limit, bool)
        and turn_limit in _TURN_TIME_LIMITS
    ):
        room.turn_time_limit = turn_limit
    player_index = room.add_player(player_name, ws)
    await send(
        ws,
        {
            "type": "room_created",
            "room_code": room.code,
            "player_index": player_index,
            "players": [p["name"] for p in room.players],
            "kind": room.kind,
            "public": room.public,
            **_settings_of(room),
            "seat_token": room.players[player_index]["token"],
        },
    )
    return room


async def _send_room_joined(ws: WebSocket, room: Room, player_index: int):
    """Tell a player what the waiting room that they entered looks like."""
    await send(
        ws,
        {
            "type": "room_joined",
            "room_code": room.code,
            "player_index": player_index,
            "is_host": player_index == 0,
            "players": [p["name"] for p in room.players],
            "ai_players": [room.players[i]["name"] for i in sorted(room.ai_players)],
            "kind": room.kind,
            "public": room.public,
            **_settings_of(room),
            "seat_token": room.players[player_index]["token"],
        },
    )


async def _announce_player(room: Room, index: int):
    """Tell the waiting room about the player who took this seat."""
    player = room.players[index]
    await room.broadcast(
        {
            "type": "player_joined",
            "player_name": player["name"],
            "player_count": room.player_count,
            "players": [p["name"] for p in room.players],
            "is_ai": index in room.ai_players,
        },
        exclude=player["ws"],
    )


async def _handle_join_room(ws: WebSocket, data: Dict[str, Any]) -> Room | None:
    """Handle the ``join_room`` action and return the Room if successful.

    The token of a seat opens it again at any time. Without the token, for
    example on another device, the name opens the seat of a disconnected player.
    """
    room_code = data.get("room_code", "")
    player_name = _clean_player_name(data, "Player")
    if not isinstance(room_code, str) or player_name is None:
        await _send_bad_request(ws, "Invalid room code or player name")
        return None
    room = room_manager.get_room(room_code)
    seat = room.seat_of(data.get("seat_token")) if room is not None else None
    if seat is None and data.get("only_seat") is True:
        viewer = room.return_viewer(data.get("seat_token"), ws) if room is not None else None
        if viewer is not None:
            room.cancel_removal()
            await _send_rematch_status(room)
            await _offer_result(viewer)
            return room
        # A page with a result lost its connection and wants nothing but its seat. It
        # hears the same about a room that never existed, so this helps nobody to guess.
        await _send_error(ws, _ERR_NOT_IN_ROOM, code="seat_gone")
        return None
    address = limits.address_of(_host_of(ws))
    if seat is None and _guesses.is_used_up(address, _now()):
        # Also for a right code, or the difference would tell which one is right.
        # Whoever holds the token of a seat did not guess.
        await _send_error(ws, _ERR_TOO_MANY_CODES, code="too_many_codes")
        return None

    if room is None:
        _guesses.count(address, _now())
        await _send_error(ws, f"Koodiga {room_code} ei ole ühtegi tuba.", code="room_not_found")
        return None

    if seat is not None or room.has_disconnected_player(player_name):
        nobody_was_here = room.connected_count == 0
        if seat is not None:
            player_index = seat
            await room.move_seat(seat, ws)
        else:
            player_index = room.reconnect_player(player_name, ws)
        player_name = room.players[player_index]["name"]
        room.cancel_removal()
        if not room.started:
            await _send_room_joined(ws, room, player_index)
            return room
        await send(
            ws,
            {
                "type": "reconnected",
                "room_code": room.code,
                "player_index": player_index,
                "players": [p["name"] for p in room.players],
                "seat_token": room.players[player_index]["token"],
            },
        )
        await room.broadcast(
            {
                "type": "player_reconnected",
                "player_name": player_name,
            },
            exclude=ws,
        )
        if room.game is not None:
            if nobody_was_here:
                _arm_turn_timer(room)  # time stood still while the room was empty
            await room.send_game_state(player_index)
            if nobody_was_here:
                await _maybe_run_ai_turn(room)  # and so did the computer
            if room.game.game_over:
                await send(ws, serialize_game_over(room.game, room.time_penalties()))
                await _offer_result(room.players[player_index])
        return room

    if room.started:
        # Also the answer to a player without the token whose old connection
        # the server still holds as alive, so the client tries again for a while.
        away = room.names_away
        message = _ERR_GAME_RUNNING_WHO if away else _ERR_GAME_RUNNING
        await _send_error(ws, message, code="game_started", room_code=room.code, away=away)
        return None

    if room.player_count >= 4:
        await _send_error(ws, _ERR_ROOM_FULL, code="room_full")
        return None

    returning = room.take_missing(data.get("seat_token"))
    if returning is not None:
        player_name = returning["name"]
    elif room.is_name_taken(player_name):
        await _send_error(
            ws, "See nimi on toas juba kasutusel — vali teine nimi", code="name_taken"
        )
        return None

    player_index = room.add_player(player_name, ws)
    room.cancel_removal()
    await _send_room_joined(ws, room, player_index)
    await _announce_player(room, player_index)
    if room.rematch_open:
        if returning is None:
            enough = False  # a new guest does not complete the group
        elif returning.get("watches"):
            enough = room.player_count >= 2  # this was the button "Mängi uuesti"
        else:
            enough = room.connected_count >= 2 and not returning.get("host_starts")
        await _go_on_with_rematch(room, enough)
    else:
        await _replace_lost_host(room)
    return room


async def _handle_start_game(ws: WebSocket, room: Room):
    """Start the game in the room (host only, with enough players)."""
    if room.started:
        await _send_error(ws, _ERR_ALREADY_STARTED)
        return

    # Only the host (first player) can start — the client only shows the
    # button to the host, but the action must be enforced server-side too
    if room.get_player_index(ws) != 0:
        await _send_error(ws, _ERR_HOST_STARTS)
        return

    if room.player_count < 2:
        await _send_error(ws, _ERR_TOO_FEW_PLAYERS)
        return

    await _start_game(room)


def _new_game(room: Room) -> GameState:
    return GameState(
        num_players=room.player_count,
        wordlist=_shared_wordlist(),
        form_index=_shared_form_index() if room.kind == "forms" else None,
        domino=room.kind == "domino",
    )


async def _start_game(room: Room):
    """Deal the tiles to everybody who has a seat and begin."""
    # Randomize player order
    random.shuffle(room.players)

    room.index_ai_players()

    room.game = _new_game(room)
    # Overwrite default player names with the ones chosen in the lobby
    for i, player_info in enumerate(room.players):
        room.game.players[i].name = player_info["name"]

    room.init_game_clock(room.player_count)
    room.started = True
    room.started_at = time.time()
    # Nobody waits for them any more, so the invitation on their screen goes
    left_out, room.viewers, room.absent, room.rematch_open = room.viewers, [], [], False
    for viewer in left_out:
        await send(viewer["ws"], {"type": "rematch", "players": [], "waiting_for": []})
    first_player_name = room.game.players[0].name
    await room.broadcast(
        {
            "type": "game_started",
            "first_player": first_player_name,
        }
    )
    await _go_on(room)


async def _send_rematch_status(room: Room):
    """Tell everybody who wants another game, who is missing, and which seat is theirs.

    The seats move when somebody loses the connection, and the first one can
    start the game, so each player needs to hear about the own seat again.
    """
    status = {
        "type": "rematch",
        "players": [p["name"] for i, p in enumerate(room.players) if i not in room.ai_players],
        "waiting_for": room.missing_for_rematch,
        "seats": [p["name"] for p in room.players],
    }
    for i, player in enumerate(room.players):
        if player["ws"] is not None:
            await send(player["ws"], {**status, "player_index": i, "is_host": i == 0})
    for viewer in room.viewers:
        await send(viewer["ws"], {**status, "player_index": None, "is_host": False})


async def _go_on_with_rematch(room: Room, enough: bool):
    """Start the next game when nobody is missing and *enough* players are there."""
    if room.started:
        return  # two people pressed at the same moment
    if enough and not room.missing_for_rematch:
        await _start_game(room)
    else:
        await _send_rematch_status(room)


async def _handle_play_again(ws: WebSocket, room: Room):
    """Take the player from the result of a game into the next one in this room.

    The game starts by itself when everybody who saw the result has asked for
    it. Until then the first one waits in the waiting room, and can also start
    without the others, add a computer or invite somebody else.
    """
    if room.game is not None and room.game.game_over and room.get_player_index(ws) is not None:
        room.open_rematch()
    if room.started or not room.is_viewer(ws):
        await _send_error(ws, _ERR_GAME_RUNNING, code="game_started")
        return
    if room.player_count >= 4:
        await _send_error(ws, _ERR_ROOM_FULL, code="room_full")
        return

    player_index = room.seat_viewer(ws)
    room.cancel_removal()
    await _send_room_joined(ws, room, player_index)
    await _announce_player(room, player_index)
    await _go_on_with_rematch(room, enough=room.player_count >= 2)


async def _handle_set_public(ws: WebSocket, room: Room, data: Dict[str, Any]):
    """Show the waiting game on the first page of everybody, or hide it again."""
    public = data.get("public")
    # The page offers this to the host only, and only in the waiting room
    if room.started or room.get_player_index(ws) != 0 or not isinstance(public, bool):
        await _send_bad_request(ws, "Only the host can do this, before the game")
        return
    room.public = public
    await room.broadcast({"type": "visibility", "public": public})


async def _handle_add_ai(ws: WebSocket, room: Room, data: Dict[str, Any]):
    """Add an AI player to the room (host only, before game starts)."""
    if room.started:
        await _send_error(ws, _ERR_ALREADY_STARTED)
        return

    # Only the host (first player) can add AI players
    host_idx = room.get_player_index(ws)
    if host_idx != 0:
        await _send_error(ws, _ERR_HOST_ADDS_AI)
        return

    if room.player_count >= 4:
        await _send_error(ws, _ERR_SEATS_TAKEN)
        return

    difficulty = data.get("difficulty", "easy")
    # Legacy names map onto the two modes (see game/ai_player.py)
    difficulty = {"medium": "strong", "hard": "strong", "fast": "strong"}.get(
        difficulty, difficulty
    )
    if difficulty not in ("easy", "strong"):
        difficulty = "easy"

    # Generate AI name, mode visible to the players
    base_name = "Arvuti (lihtne)" if difficulty == "easy" else "Arvuti (tugev)"
    index = room.add_ai_player(room.free_computer_name(base_name), difficulty)
    await _announce_player(room, index)


async def _game_on_turn(ws: WebSocket, room: Room) -> Optional[GameState]:
    """The game, if this player may act in it now. Otherwise the player hears why not."""
    game = room.game
    if game is None or game.game_over:
        await _send_error(ws, _ERR_NO_GAME)
        return None
    if room.get_player_index(ws) != game.current_player_idx:
        await _send_error(ws, _ERR_NOT_YOUR_TURN)
        return None
    if room.must_wait(game.current_player_idx):
        approval = room.open_move.awaits
        await _send_error(ws, _ERR_AWAITING_FORCE_ACKS if approval else _ERR_AWAITING_ANSWER)
        return None
    return game


def _settle_last_move(room: Room) -> Optional[Dict[str, str]]:
    """The next player has acted, so the last move stands for good.

    Only the player who challenged it can act before the answer, and gives
    the challenge up by that (see Room.must_wait). The result is for
    _tell_given_up. That comes after the action: while a message is on its
    way, other messages and the end of the time find a finished turn.
    """
    given_up = _names_of_challenge(room)
    room.settle_last_move()
    return given_up


async def _tell_given_up(room: Room, given_up: Optional[Dict[str, str]]):
    """Tell that the challenger played on, if there was a challenge."""
    if given_up is not None:
        text = f"{given_up['challenger']} loobus vaidlustamisest ja käik jäi kehtima."
        await _tell_end_of_challenge(room, given_up, "withdrawn", text)


async def _show_tiles_of_turn(room: Room):
    """The player has laid tiles, so the last move stands, and everybody sees the board."""
    given_up = _settle_last_move(room)
    room.game.validate_current_placement()
    if given_up is not None:
        _arm_turn_timer(room)  # the time stood still during the challenge
        await _tell_given_up(room, given_up)
    await room.broadcast_game_state()


async def _handle_place_tile(ws: WebSocket, room: Room, data: Dict[str, Any]):
    """Place a tile on the board."""
    game = await _game_on_turn(ws, room)
    if game is None:
        return

    pos = _get_board_position(game, data)
    tile_idx = _get_int(data, "tile_idx")

    if pos is None or tile_idx is None:
        await _send_bad_request(ws, "Missing or invalid row, col, or tile_idx")
        return
    row, col = pos

    if not 0 <= tile_idx < len(game.current_player.rack):
        await _send_bad_request(ws, "Invalid tile_idx")
        return

    designated_letter = data.get("designated_letter")
    if designated_letter is not None:
        if (
            not isinstance(designated_letter, str)
            or designated_letter.lower() not in _VALID_LETTERS
        ):
            await _send_bad_request(ws, "Invalid designated_letter")
            return

    success = game.place_tile(row, col, tile_idx, designated_letter=designated_letter)
    if not success:
        is_taken = game.board[row][col] is not None
        await _send_error(ws, _ERR_SQUARE_TAKEN if is_taken else _ERR_PAIR_ROOM)
        return
    await _show_tiles_of_turn(room)


async def _handle_place_supply_tile(ws: WebSocket, room: Room, data: Dict[str, Any]):
    """Place one of the foreign letters that lie beside the board of a form game."""
    game = await _game_on_turn(ws, room)
    if game is None:
        return

    pos = _get_board_position(game, data)
    letter = data.get("letter")
    if pos is None or not isinstance(letter, str) or letter not in FOREIGN_LETTERS:
        await _send_bad_request(ws, "Missing or invalid row, col, or letter")
        return

    if not game.place_supply_tile(*pos, letter):
        await _send_error(ws, _ERR_SQUARE_TAKEN if game.board[pos[0]][pos[1]] else _ERR_SUPPLY)
        return
    await _show_tiles_of_turn(room)


async def _handle_remove_tile(ws: WebSocket, room: Room, data: Dict[str, Any]):
    """Remove a previously placed tile from the board."""
    game = await _game_on_turn(ws, room)
    if game is None:
        return

    pos = _get_board_position(game, data)
    if pos is None:
        await _send_bad_request(ws, "Missing or invalid row or col")
        return
    row, col = pos

    success = game.remove_tile(row, col)
    if not success:
        await _send_error(ws, _ERR_NOTHING_TO_REMOVE)
        return

    game.validate_current_placement()
    await room.broadcast_game_state()


async def _handle_move_tile(ws: WebSocket, room: Room, data: Dict[str, Any]):
    """Take a tile of this turn to another square, or let it change places with the one there."""
    game = await _game_on_turn(ws, room)
    if game is None:
        return

    start = _get_board_position(game, data)
    end = _get_board_position(game, data, "to_row", "to_col")
    if start is None or end is None:
        await _send_bad_request(ws, "Missing or invalid row, col, to_row, or to_col")
        return
    if start not in game.current_turn_tiles:
        await _send_error(ws, _ERR_NOTHING_TO_REMOVE)
        return

    if not game.move_tile(*start, *end):
        is_taken = game.board[end[0]][end[1]] is not None
        await _send_error(ws, _ERR_SQUARE_TAKEN if is_taken else _ERR_PAIR_ROOM)
        return
    game.validate_current_placement()
    await room.broadcast_game_state()


async def _refuse_move(ws: WebSocket, room: Room, refusal: Refusal):
    """Tell the player why the move is not allowed. The tiles stay on the board."""
    unknown = room.game.word_validator.unknown_words
    if refusal is Refusal.UNKNOWN_WORDS:
        _log_words(room, "refused", unknown)
    await send(
        ws,
        {
            "type": "move_refused",
            "reason": refusal.value,
            "words": [word.upper() for word in unknown],
        },
    )


def _log_words(room: Room, outcome: str, words: List[str]):
    """Log each word at most once per game and outcome, however often it is tried.

    An address has a share for each day. Beyond it the words are lost, which
    costs some statistics, while a full file would lose the words of everybody.
    """
    new = []
    for word in words:
        if (outcome, word) in room.logged_words or _words_to_log.is_used_up(room.address, _now()):
            continue
        _words_to_log.count(room.address, _now())
        room.logged_words.add((outcome, word))
        new.append(word)
    if new:
        word_log.add(outcome, new)


async def _handle_recall_tiles(ws: WebSocket, room: Room):
    """Return all tiles placed this turn to the player's rack."""
    game = await _game_on_turn(ws, room)
    if game is None:
        return
    _take_back_tiles(game)
    await room.broadcast_game_state()


def _take_back_tiles(game: GameState):
    """Return the tiles of this turn to the rack."""
    for row, col in list(game.current_turn_tiles):
        game.remove_tile(row, col)
    game.validate_current_placement()


async def _handle_hint(ws: WebSocket, room: Room):
    """Lay an allowed word on the board as a trial; the player confirms or takes it back.

    The easy computer's choice is a middling move, so the hint helps a player
    out but does not play the game. One turn has one hint, because a new word
    at every press would let the player look through all the moves.
    """
    game = await _game_on_turn(ws, room)
    if game is None:
        return
    if not room.hints:
        await _send_error(ws, _ERR_NO_HINTS)
        return

    _take_back_tiles(game)
    if room.turn_hint is None:
        turn = len(room.move_history)

        def wanted() -> bool:
            """Whether the player still waits for this very search."""
            return (
                room.game is game
                and not game.game_over
                and len(room.move_history) == turn
                and room.turn_hint is None  # another request, after a reload, was faster
                and not game.current_turn_tiles
                and room.connected_count > 0
            )

        # A blank is worth keeping, and each one makes the search ten times longer
        for max_blanks in range(game.current_player.rack.count("_") + 1):
            move = await _choose_move(room, "easy", wanted, max_blanks)
            if not wanted():
                return
            if move is not None:
                break
        room.turn_hint = [move] if move is not None else []
        if room.must_wait(game.current_player_idx):
            return  # somebody challenged the last move meanwhile; the hint can be asked for again

    if room.turn_hint:
        _lay_tiles(game, room.turn_hint[0])
        await _show_tiles_of_turn(room)
    else:
        await room.broadcast_game_state()
        await send(ws, {"type": "no_hint"})


async def _do_commit(ws: WebSocket, room: Room, force: bool = False, claim: Any = None):
    """Shared commit logic for normal and forced commits.

    *claim* is the field that the player claims in a form game. A forced move
    has none: it holds a word that nobody knows, and so nobody knows its form.
    """
    game = await _game_on_turn(ws, room)
    if game is None:
        return

    if not game.current_turn_tiles:
        await _send_error(ws, _ERR_NO_TILES_PLACED)
        return
    game.validate_current_placement()
    refusal = game.word_validator.refusal
    if refusal is not None and not (force and refusal is Refusal.UNKNOWN_WORDS):
        await _refuse_move(ws, room, refusal)
        return
    force = refusal is not None  # a word of the dictionary needs no approval

    offer = None
    if claim is not None:
        offer = next((offer for offer in game.form_offers() if offer.field == claim), None)
        if offer is None:
            await _send_bad_request(ws, "The move does not offer this field")
            return

    author = game.current_player_idx
    player_name = game.current_player.name
    described = _describe_move(game, force, offer)
    move = OpenMove(author, before=game.snapshot())
    if force:
        move.unknown_words = list(game.word_validator.unknown_words)
        move.awaits = room.approvers(author)

    if not game.commit_turn(force=force, settle=False, claim=claim):
        await _send_bad_request(ws, "The move cannot be committed")
        return
    room.open_move = move
    if game.last_move_ends_game and not move.awaits:
        room.settle_last_move()  # nobody acts after it, and the dictionary knows the word

    room.record_move({**described, "challengeable": True})

    # Post move to chat with score breakdown
    await _announce(room, f"{player_name}: {_score_text(described)}", about_move=True)
    if force:
        forced_words = ", ".join(move.unknown_words).upper()
        notice = f"Sõna {forced_words} ei ole sõnastikus — vajab teiste mängijate heakskiitu."
        await _announce(room, notice)

    await _go_on(room)


async def _handle_commit_turn(ws: WebSocket, room: Room, data: Optional[Dict[str, Any]] = None):
    """Commit the current turn if all words are valid."""
    await _do_commit(ws, room, claim=(data or {}).get("claim"))


async def _handle_force_commit(ws: WebSocket, room: Room):
    """Force-commit the current turn, bypassing word validation.

    Forced words need human approval; with no human opponents the
    approval set would be empty and any garbage word would commit
    unopposed, so force-commit is rejected outright (see issue #37).
    """
    if not room.approvers(room.get_player_index(ws)):
        await _send_error(ws, _ERR_NOBODY_TO_APPROVE)
        return
    await _do_commit(ws, room, force=True)


async def _handle_pass_turn(ws: WebSocket, room: Room):
    """Pass (forfeit) the current turn."""
    game = await _game_on_turn(ws, room)
    if game is None:
        return

    await _pass(room)


def _exchanged(game: GameState, count: int) -> str:
    """What was exchanged; a tile of Doomino can hold two letters."""
    if game.kind == "domino":
        return "ühe klotsi" if count == 1 else f"{count} klotsi"
    return "ühe tähe" if count == 1 else f"{count} tähte"


async def _handle_exchange_tiles(ws: WebSocket, room: Room, data: Dict[str, Any]):
    """Exchange selected tiles with the bag."""
    game = await _game_on_turn(ws, room)
    if game is None:
        return

    tile_indices = data.get("tile_indices")
    if (
        not isinstance(tile_indices, list)
        or len(tile_indices) > (sum(RACK.values()) if game.kind == "domino" else RACK_SIZE)
        or not all(isinstance(i, int) and not isinstance(i, bool) for i in tile_indices)
    ):
        await _send_bad_request(ws, "Missing or invalid tile_indices")
        return

    if not game.can_exchange(tile_indices):
        is_domino = game.kind == "domino"
        await _send_error(ws, _ERR_BAG_LACKS_SORT if is_domino else _ERR_BAG_TOO_EMPTY)
        return

    player_name = game.current_player.name
    count = len(tile_indices)
    move = {
        "action": "exchange",
        "player_name": player_name,
        "seat": game.current_player_idx,
        "tile_count": count,
    }
    given_up = _settle_last_move(room)
    game.exchange_tiles(tile_indices)
    room.record_move(move)
    await _tell_given_up(room, given_up)

    await _announce(
        room,
        f"{player_name} vahetas {_exchanged(game, count)}.",
        about_move=True,
    )

    await _go_on(room)


async def _handle_designate_blank(ws: WebSocket, room: Room, data: Dict[str, Any]):
    """Designate a letter for a blank tile already placed on the board.

    This is handled during ``place_tile`` via the ``designated_letter`` field,
    but this action allows retroactive designation if needed by a client.
    """
    game = await _game_on_turn(ws, room)
    if game is None:
        return

    pos = _get_board_position(game, data)
    letter = data.get("letter")

    if pos is None or not isinstance(letter, str) or letter.lower() not in _VALID_LETTERS:
        await _send_bad_request(ws, "Missing or invalid row, col, or letter")
        return
    row, col = pos

    if pos not in game.current_turn_tiles or pos not in game.blank_designations:
        await _send_error(ws, _ERR_NO_BLANK_THERE)
        return

    game.board[row][col] = letter.lower()
    game.blank_designations[pos] = letter.lower()
    game.validate_current_placement()
    await room.broadcast_game_state()


async def _handle_chat(ws: WebSocket, room: Room, data: Dict[str, Any]):
    """Broadcast a chat message from a player to everyone in the room."""
    player_index = room.get_player_index(ws)
    if player_index is None:
        return

    text = data.get("text")
    if not isinstance(text, str):
        return
    text = text[:_MAX_CHAT_LENGTH]
    if not text.strip():
        return

    await room.broadcast(
        {
            "type": "chat",
            "player_name": room.players[player_index]["name"],
            "seat": player_index,
            "text": text,
        }
    )


async def _handle_force_ack(ws: WebSocket, room: Room):
    """The player approves the word that is not in the dictionary."""
    player_index = room.get_player_index(ws)
    move = room.open_move
    if move is None or player_index not in move.awaits:
        return
    given_up = _names_of_challenge(room) if move.challenger == player_index else None
    if given_up is not None:
        move.challenger = None
    move.awaits.remove(player_index)
    if not move.awaits:
        _log_words(room, "approved", move.unknown_words)
    _settle_approved_word(room)

    await _announce(room, f"{room.players[player_index]['name']} kiitis sõna heaks.")
    if given_up is not None:
        await _tell_end_of_challenge(room, given_up, "withdrawn")
    await _go_on(room)


def _settle_approved_word(room: Room):
    """The word stands once nobody has to answer about it; it can end the game."""
    move = room.open_move
    if move is not None and move.unknown_words and not move.unsettled:
        room.settle_last_move()


async def _handle_challenge(ws: WebSocket, room: Room):
    """A player challenges the last committed word.

    The challenged person is asked to take the move back. A computer has
    nobody to ask, so its move goes at once.
    """
    game = room.game
    if game is None or game.game_over:
        await _send_error(ws, _ERR_NO_GAME)
        return
    challenger = room.get_player_index(ws)
    if challenger is None:
        await _send_error(ws, _ERR_NOT_IN_ROOM)
        return
    move = room.open_move
    if move is None:
        await _send_error(ws, _ERR_NOT_CHALLENGEABLE)
        return
    if challenger == move.author:
        await _send_error(ws, _ERR_OWN_MOVE)
        return
    if move.challenger is not None:
        await _send_error(ws, _ERR_CHALLENGE_PENDING)
        return
    if not move.may_be_challenged_by(challenger):
        await _send_error(ws, _ERR_NOT_CHALLENGEABLE)
        return

    if move.author in room.ai_players:
        words = [entry["word"].lower() for entry in room.move_history[-1]["words"]]
        room.challenged_words.update(words)
        _log_words(room, "challenged", words)
        await _take_move_back(room, challenger)
        return

    if room.players[move.author]["ws"] is None:  # nobody would answer
        if move.unknown_words:
            await _take_move_back(room, challenger)
        else:
            await _send_error(ws, _ERR_AUTHOR_AWAY)
        return

    move.challenger = challenger
    move.challenged_by.add(challenger)
    move.challenged_at = asyncio.get_running_loop().time()
    asyncio.ensure_future(_answer_timeout(room, move, move.challenged_at))
    _arm_turn_timer(room)  # the time stands still until the answer
    names = _names_of_challenge(room)
    await room.broadcast({"type": "challenge", **names})
    await _announce(room, "{challenger} vaidlustab mängija {challenged} käigu.".format(**names))
    await room.broadcast_game_state()


def _names_of_challenge(room: Room) -> Optional[Dict[str, str]]:
    """Who challenges whom, or None when no challenge is open."""
    move = room.open_move
    if move is None or move.challenger is None:
        return None
    return {
        "challenger": room.players[move.challenger]["name"],
        "challenged": room.players[move.author]["name"],
    }


async def _tell_end_of_challenge(room: Room, names: Dict[str, str], result: str, text: str = ""):
    """Tell everybody how a challenge ended, in the chat with *text*."""
    await room.broadcast({"type": "challenge_resolved", "result": result, **names})
    if text:
        await _announce(room, text)


async def _challenge_of_own_move(ws: WebSocket, room: Room) -> Optional[OpenMove]:
    """The move of this player that somebody challenges. Otherwise the player hears why not."""
    move = room.open_move
    if move is None or move.challenger is None:
        await _send_error(ws, _ERR_CHALLENGE_OVER)
        return None
    player_index = room.get_player_index(ws)
    if player_index != move.author:
        stranger = player_index is None
        await _send_error(ws, _ERR_NOT_IN_ROOM if stranger else _ERR_NOT_CHALLENGED)
        return None
    return move


async def _handle_challenge_accept(ws: WebSocket, room: Room):
    """The challenged player takes the move back."""
    move = await _challenge_of_own_move(ws, room)
    if move is not None:
        await _take_move_back(room, move.challenger)


async def _take_move_back(room: Room, challenger: int):
    """Undo the last move and let the one who made it play again."""
    room.open_move.challenger = challenger
    names = _names_of_challenge(room)
    room.take_last_move_back()
    room.record_move({"action": "challenge_accepted", **names})
    await _tell_end_of_challenge(room, names, "accepted")
    await _announce(room, f"{names['challenged']} võttis käigu tagasi.", about_move=True)
    await _go_on(room)


async def _handle_challenge_refuse(ws: WebSocket, room: Room):
    """The challenged player lets the move stand; others can still challenge it."""
    move = await _challenge_of_own_move(ws, room)
    if move is not None:
        await _let_move_stand(room, "refused", "{} keeldus käiku tagasi võtmast.")


async def _let_move_stand(room: Room, result: str, text: str):
    """The challenge is over, and the game goes on if no approval is lacking.

    *text* tells it in the chat with the name of the challenged player.
    """
    names = _names_of_challenge(room)
    room.open_move.challenger = None
    _settle_approved_word(room)
    await _tell_end_of_challenge(room, names, result, text.format(names["challenged"]))
    await _go_on(room)


async def _answer_timeout(room: Room, move: OpenMove, challenged_at: float):
    """Let the move stand when its player does not answer: the whole game waits for that."""
    await asyncio.sleep(_ANSWER_SECONDS)
    is_open = room.open_move is move and move.challenger is not None
    if is_open and move.challenged_at == challenged_at:
        await _let_move_stand(room, "lapsed", "{} ei vastanud minuti jooksul.")


# ---- WebSocket endpoint ----


async def _dispatch(ws: WebSocket, room: Room | None, data: Dict[str, Any]) -> Room | None:
    """Dispatch one client message to its handler. Returns the (possibly new) room."""
    action = data.get("action")

    if action in ("create_room", "join_room"):
        handler = _handle_create_room if action == "create_room" else _handle_join_room
        entered = await handler(ws, data)
        if entered is None:
            return room
        if room is not None and room is not entered:
            # One connection sits in one room. Otherwise the old room's game
            # goes on to appear on the player's screen, but cannot be played.
            await _cleanup_connection(room, ws, on_purpose=True)
        return entered

    elif room is None:
        await _send_error(ws, _ERR_NO_ROOM)

    elif action == "start_game":
        await _handle_start_game(ws, room)

    elif action == "leave_room":
        await _cleanup_connection(room, ws, on_purpose=True)
        return None

    elif action == "add_result":
        await _handle_add_result(ws, room, data)

    elif action == "play_again":
        await _handle_play_again(ws, room)

    elif action == "set_public":
        await _handle_set_public(ws, room, data)

    elif action == "add_ai":
        await _handle_add_ai(ws, room, data)

    elif action == "place_tile":
        await _handle_place_tile(ws, room, data)

    elif action == "place_supply_tile":
        await _handle_place_supply_tile(ws, room, data)

    elif action == "recall_tiles":
        await _handle_recall_tiles(ws, room)

    elif action == "hint":
        await _handle_hint(ws, room)

    elif action == "remove_tile":
        await _handle_remove_tile(ws, room, data)
    elif action == "move_tile":
        await _handle_move_tile(ws, room, data)

    elif action == "commit_turn":
        await _handle_commit_turn(ws, room, data)

    elif action == "force_commit":
        await _handle_force_commit(ws, room)

    elif action == "pass_turn":
        await _handle_pass_turn(ws, room)

    elif action == "exchange_tiles":
        await _handle_exchange_tiles(ws, room, data)

    elif action == "designate_blank":
        await _handle_designate_blank(ws, room, data)

    elif action == "chat":
        await _handle_chat(ws, room, data)

    elif action == "force_ack":
        await _handle_force_ack(ws, room)

    elif action == "challenge":
        await _handle_challenge(ws, room)

    elif action == "challenge_accept":
        await _handle_challenge_accept(ws, room)

    elif action == "challenge_refuse":
        await _handle_challenge_refuse(ws, room)

    else:
        await _send_bad_request(ws, f"Unknown action: {action}")

    return room


async def _leave_rematch(room: Room, ws: WebSocket, on_purpose: bool):
    """Somebody is gone between two games in this room."""
    was_viewer = room.is_viewer(ws)
    if not was_viewer and room.get_player_index(ws) is None:
        return  # the old connection of somebody who is back
    if not on_purpose:
        # Most likely the phone sleeps or shows another app. The client returns
        # by itself, so the others go on waiting, and the first of them can
        # start without this person.
        room.set_absent(ws)
        await _send_rematch_status(room)
        return
    room.remove_player(ws)
    room.remove_viewer(ws)
    # Two people who waited only for this one need no further tap. One person
    # alone with the computers may prefer to invite somebody else.
    await _go_on_with_rematch(room, enough=was_viewer and room.connected_count >= 2)


async def _cleanup_connection(room: Room | None, ws: WebSocket, on_purpose: bool = False):
    """Release the player's slot (or preserve it for reconnection) after a socket dies.

    *on_purpose* tells a player who pressed "Lahku" from a lost connection.
    """
    if room is None:
        return
    if room.rematch_open:
        await _leave_rematch(room, ws, on_purpose)
    elif room.started:
        # Game in progress: preserve slot for reconnection
        idx = room.disconnect_player(ws)
        if idx is not None:
            player_name = room.players[idx]["name"]
            await room.broadcast(
                {
                    "type": "player_disconnected",
                    "player_name": player_name,
                }
            )
            # Nobody else can answer a challenge against this player (issue #36)
            move = room.open_move
            if move is not None and move.challenger is not None and move.author == idx:
                await _let_move_stand(
                    room,
                    "dropped",
                    "{} katkestas ühenduse — vaidlustus tühistati, sõna jäi lauale.",
                )
            if on_purpose:
                await _stop_waiting_for(room, idx)
    else:
        await _leave_waiting_room(room, ws, on_purpose)
    if room.connected_count == 0 and not room.viewers:
        _put_empty_room_on_hold(room)


async def _leave_waiting_room(room: Room, ws: WebSocket, on_purpose: bool):
    """Somebody is gone before the first game in this room."""
    index = room.get_player_index(ws)
    if index is None:
        return
    others_wait = room.connected_count > 1
    if index > 0 or (on_purpose and others_wait):
        await _free_waiting_seat(room, index)
    else:
        # The host often leaves the page to send the code to a friend, so the
        # seat waits. It is the only one that can start the game, and so it
        # does not wait for long when somebody else is there.
        room.disconnect_player(ws)
        room.host_lost_at = _now()
        asyncio.ensure_future(_replace_lost_host(room, after=_HOST_AWAY_SECONDS))


async def _free_waiting_seat(room: Room, index: int):
    """Take the seat away and tell the others who left; the first of them is the host now."""
    name = room.free_seat(index)
    names = [p["name"] for p in room.players]
    left = {"type": "player_left", "player_name": name, "players": names}
    for i, player in enumerate(list(room.players)):
        if player["ws"] is not None:
            await send(player["ws"], {**left, "player_index": i, "is_host": i == 0})


async def _replace_lost_host(room: Room, after: float = 0):
    """Free the seat of a host who does not come back, if somebody waits for the game."""
    await asyncio.sleep(after)
    if room.started or room.rematch_open or room.connected_count == 0:
        return
    away = _now() - room.host_lost_at
    if room.players[0]["ws"] is None and away > _HOST_AWAY_SECONDS - 1:  # a timer can end early
        await _free_waiting_seat(room, 0)


async def _stop_waiting_for(room: Room, player_index: int):
    """This player left the game with the button, so no word needs the approval any more."""
    room.players[player_index]["left"] = True
    move = room.open_move
    if move is not None and player_index in move.awaits:
        move.awaits.remove(player_index)
        _settle_approved_word(room)
        await _go_on(room)


def _put_empty_room_on_hold(room: Room):
    """Stop the time in a room that everybody left, and remove it if nobody returns."""
    room.hold_turn_timer()
    room.stop_clock()
    if room.is_finished and room.everybody_left:
        room_manager.remove_room(room.code)
        return
    room.schedule_removal(_seconds_when_empty(room), _remover(room))


def _seconds_when_empty(room: Room) -> int:
    """How long the server keeps this room after everybody has left."""
    return _EMPTY_GAME_SECONDS if room.started and not room.is_finished else _EMPTY_WAITING_SECONDS


def _remover(room: Room) -> Callable[[], None]:
    return lambda: room_manager.remove_room(room.code)


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    """Serve a connection until it ends, unless its address has too many of them."""
    await ws.accept()
    address = limits.address_of(_host_of(ws))
    if address is None:
        await _serve(ws)
        return
    if _connections[address] >= limits.CONNECTIONS_PER_ADDRESS:
        await _send_error(ws, _ERR_TOO_MANY_CONNECTIONS, code="too_many_connections")
        if ws.application_state is WebSocketState.CONNECTED:
            await ws.close(1008)
        return
    _connections[address] += 1
    try:
        await _serve(ws)
    finally:
        _connections[address] -= 1
        if not _connections[address]:
            del _connections[address]


async def _serve(ws: WebSocket):
    """Read the messages of one connection. Clients send JSON actions, receive JSON events.

    A malformed or malicious message must never take down the connection
    loop with the player slot still attached: handler errors are caught and
    answered with an error frame, and slot cleanup runs on every exit path.

    The loop itself has to notice when the connection is closed. A handler
    does not tell it, because ``send`` hides that error, and each later read
    would fail at once: the loop would go round without ever waiting, and no
    other player would get a turn.
    """
    room: Room | None = None
    clock = asyncio.get_running_loop().time
    pace = limits.Pace(clock())

    try:
        while ws.application_state is WebSocketState.CONNECTED:
            pause = pace.wait(clock())
            if pause:
                await asyncio.sleep(pause)
            try:
                data = encodable(await ws.receive_json())
            except (ValueError, KeyError, TypeError, RecursionError):
                # Not JSON, a binary frame, or lists in lists without end
                await _send_bad_request(ws, "Message must be a JSON object")
                continue

            if not isinstance(data, dict):
                await _send_bad_request(ws, "Message must be a JSON object")
                continue

            try:
                room = await _dispatch(ws, room, data)
            except WebSocketDisconnect:
                raise
            except Exception:
                logger.exception("Unhandled error for action %r", data.get("action"))
                await _send_bad_request(ws, f"Invalid request: {data.get('action')!r}")

    except WebSocketDisconnect:
        pass
    finally:
        # Runs on disconnect AND on unexpected errors (e.g. a failed send),
        # so a dying connection can never leave a stale player slot behind.
        await _cleanup_connection(room, ws)


# ---- Static file serving (must come AFTER the /ws route) ----

if _WEB_DIR.is_dir():
    app.mount("/", StaticFiles(directory=str(_WEB_DIR), html=True), name="static")
