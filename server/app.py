"""FastAPI application with WebSocket endpoint for multiplayer Estonian Scrabble."""

import asyncio
import functools
import html
import logging
import mimetypes
import os
import random
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from game.ai_player import Move, select_move
from game.constants import LETTER_DISTRIBUTION, RACK_SIZE
from game.domino import RACK
from game.form_card import FOREIGN_LETTERS, Offer, offers_for
from game.forms import FormIndex, FormIndexUnavailableError
from game.state import GameState
from game.word_validator import Refusal
from wordlist import make_wordlist

from .admin import create_router
from .room import Room, RoomManager
from .serialization import serialize_game_over, serialize_offer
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
    yield


app = FastAPI(title="Estonian Scrabble Server", lifespan=_lifespan)
room_manager = RoomManager()
word_log = WordLog(os.environ.get(PATH_ENV) or None)

# Letters a blank tile may be designated as (everything except the blank itself)
_VALID_LETTERS = frozenset(k for k in LETTER_DISTRIBUTION if k != "_")
_MAX_NAME_LENGTH = 20
_MAX_CHAT_LENGTH = 200

# The kinds of games: Tavaline, Vormimäng (game/form_card.py) and Doomino (game/domino.py)
_KINDS = ("classic", "forms", "domino")

# Allowed per-turn time limits in seconds (issue #38); anything else → untimed
_TURN_TIME_LIMITS = frozenset({60, 120, 300})

# Allowed chess-clock budgets in seconds per player (issue #39)
_GAME_TIME_LIMITS = frozenset({300, 900, 1500})

# How long a room without a connected player is kept. A reload takes a second,
# but phones also drop the connection while the player is in another app, and
# the first page offers the way back to a game that was closed in the morning.
_EMPTY_GAME_SECONDS = 6 * 60 * 60
_EMPTY_WAITING_SECONDS = 10 * 60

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
_ERR_NO_GAME = "Mäng praegu ei käi"
_ERR_NOT_YOUR_TURN = "Praegu ei ole sinu käik"
_ERR_ALREADY_STARTED = "Mäng juba käib"
_ERR_HOST_STARTS = "Mängu saab alustada ainult toa looja"
_ERR_TOO_FEW_PLAYERS = "Alustada saab, kui mängijaid on vähemalt kaks"
_ERR_HOST_ADDS_AI = "Arvutivastase saab lisada ainult toa looja"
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
_ERR_OWN_MOVE = "Oma käiku ei saa vaidlustada"
_ERR_CHALLENGE_PENDING = "See käik on juba vaidlustatud"
_ERR_CHALLENGE_OVER = "See vaidlus on juba lõppenud"
_ERR_NOT_CHALLENGED = "Vastata saab ainult see, kelle käik vaidlustati"
_ERR_CANNOT_UNDO = "Seda käiku ei saa enam tagasi võtta"
_ERR_NO_ROOM = "Loo kõigepealt mäng või liitu mõne mänguga"
_ERR_AGAINST_AI_ONLY = "Arvuti vastu ei saa sõnastikuväliseid sõnu mängida"
# The player did nothing wrong: the page sent something that the server cannot read
_ERR_BAD_REQUEST = "Programmis tekkis viga. Laadi leht uuesti."

# A player more than 10 minutes into chess-clock overtime gets auto-passed
_MAX_OVERTIME = 600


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


_register_types()


@app.get("/lobby")
async def public_lobby():
    """List public rooms waiting for players, and the kinds of games on offer."""
    rooms = []
    for room in room_manager.rooms.values():
        if (
            room.public
            and not room.started
            and room.player_count < 4
            and room.players[0]["ws"] is not None  # only the host can start the game
        ):
            rooms.append(
                {
                    "code": room.code,
                    "host": room.players[0]["name"],
                    "players": room.player_count,
                    "kind": room.kind,
                }
            )
    return {"rooms": rooms, "kinds": _playable_kinds()}


@app.post("/seat")
async def seat_status(data: Dict[str, Any]):
    """Whether a player who kept the token of a seat can go on with that game.

    The token comes in the body and not in the address, so that it does not
    get into the logs.
    """
    code = data.get("room_code")
    room = room_manager.get_room(code) if isinstance(code, str) else None
    seat = room.seat_of(data.get("seat_token")) if room is not None else None
    if seat is None or (room.game is not None and room.game.game_over):
        return {"open": False, "started": False, "others": []}
    # In a waiting room a second page often belongs to a second player
    is_open = room.started or room.players[seat]["ws"] is None
    others = [p["name"] for i, p in enumerate(room.players) if i != seat]
    return {"open": is_open, "started": room.started, "others": others if is_open else []}


@app.get("/stats")
async def server_stats():
    """Live server metrics derived from active rooms."""
    rooms_list = []
    players_total = 0
    rooms_waiting = 0
    rooms_playing = 0

    for room in room_manager.rooms.values():
        status = "playing" if room.started else "waiting"
        if room.started:
            rooms_playing += 1
        else:
            rooms_waiting += 1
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
    create_router(room_manager, word_log, lambda word: _shared_wordlist().is_valid_word(word))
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
    await ws.send_json(frame)


async def _send_bad_request(ws: WebSocket, detail: str):
    """Answer a request that the page should never have sent.

    The player gets a text that helps; *detail* is for whoever looks for the fault.
    """
    await ws.send_json({"type": "error", "message": _ERR_BAD_REQUEST, "detail": detail})


def _get_int(data: Dict[str, Any], key: str) -> Optional[int]:
    """Return data[key] if it is a real int (bool excluded), else None."""
    value = data.get(key)
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


def _get_board_position(game: GameState, data: Dict[str, Any]) -> Optional[tuple]:
    """Return a validated (row, col) from the payload, or None."""
    row = _get_int(data, "row")
    col = _get_int(data, "col")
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
    name = name.strip()[:_MAX_NAME_LENGTH]
    return name or default


def _arm_turn_timer(room: Room):
    """(Re)start the turn timing for the current player, if applicable.

    Handles both timing modes: the per-turn timer (#38, timeout =
    auto-pass) and the chess clock (#39, time may run into penalized
    overtime; the auto-pass only fires as an anti-stall backstop once
    a player is more than _MAX_OVERTIME into overtime).

    Timers only run for human players, and not while a forced word
    awaits approvals. AI turns are never timed — the AI moves in
    seconds and cannot stall. Time also stands still while nobody is
    connected; otherwise the auto-pass would play the game to its end.
    """
    room.cancel_turn_timer()
    game = room.game
    if game is None or game.game_over or room.connected_count == 0:
        room.stop_clock()
        return
    if game.current_player_idx in room.ai_players or room.force_pending:
        room.stop_clock()
        return

    if room.game_time_limit:
        player_idx = game.current_player_idx
        room.start_clock(player_idx)
        backstop = max(0.0, room.clock_remaining[player_idx] + _MAX_OVERTIME)
        room._turn_timer_task = asyncio.ensure_future(_turn_timeout(room, player_idx, backstop))
    elif room.turn_time_limit:
        loop = asyncio.get_event_loop()
        room._turn_deadline = loop.time() + room.turn_time_limit
        room._turn_timer_task = asyncio.ensure_future(
            _turn_timeout(room, game.current_player_idx, room.turn_time_limit)
        )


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

    player_name = game.players[player_idx].name
    room.clear_challenge()
    game.next_player()
    room.record_move(
        {
            "action": "pass",
            "player_name": player_name,
            "timeout": True,
        }
    )
    await _announce(room, f"Aeg sai otsa — {player_name} jättis käigu vahele.", about_move=True)
    if game.game_over:
        await room.broadcast_game_over()
    else:
        _arm_turn_timer(room)
        await room.broadcast_game_state()
        await _maybe_run_ai_turn(room)


async def _maybe_run_ai_turn(room: Room):
    """If the current player is an AI, schedule their turn execution.

    Not while a forced word awaits approval: the AI's move would close the
    question for good while the server still waits for the answer. Whatever
    settles the approval calls this again.
    """
    game = room.game
    if game is None or game.game_over or room.force_pending:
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
    room: Room, difficulty: str, max_blanks: Optional[int] = None
) -> Optional[Move]:
    """Search a move for the current player in a thread, so that other games go on.

    With *max_blanks* the move uses at most so many blank tiles. It never
    forms a word that a player has challenged in this game.
    game.wordlist.strict is resolved in there too: its first access may load
    the strict dictionary, which takes seconds.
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
        """Whether this turn is over: time ran out, or a move before it was taken back."""
        return (
            room.game is not game
            or game.game_over
            or game.current_player_idx != player_idx
            or len(room.move_history) != turn
        )

    # Small delay for natural feel
    await asyncio.sleep(1.5)
    if overtaken():
        return

    difficulty = room.players[player_idx].get("difficulty", "medium")
    move = await _choose_move(room, difficulty)
    if overtaken():
        return

    player_name = game.players[player_idx].name

    if move is None:
        # No valid move — pass
        room.clear_challenge()
        game.next_player()
        room.record_move(
            {
                "action": "pass",
                "player_name": player_name,
            }
        )
        await _announce(room, f"{player_name} jättis käigu vahele.", about_move=True)
        if game.game_over:
            await room.broadcast_game_over()
        else:
            _arm_turn_timer(room)
            await room.broadcast_game_state()
            await _maybe_run_ai_turn(room)
    else:
        room.clear_challenge()
        # Before the tiles are laid, or a move taken back would leave them on the board
        if room.one_human:
            room.save_snapshot(player_name)
        _lay_tiles(game, move)
        claim = next(iter(game.form_offers()), None)
        described = _describe_move(game, force=False, claim=claim)

        # The new tiles are drawn at once: nobody sees the AI's rack, and the
        # snapshot puts them back into the bag.
        success = game.commit_turn(claim=claim.field if claim else None)
        if not success:
            # Shouldn't happen with AI-generated moves, but handle gracefully
            room.clear_challenge()
            game.next_player()
            room.record_move({"action": "pass", "player_name": player_name})
            _arm_turn_timer(room)
            await room.broadcast_game_state()
            await _maybe_run_ai_turn(room)
            return

        room.record_move({**described, "challengeable": room.one_human})

        # Post move to chat
        await _announce(room, f"{player_name}: {_score_text(described)}", about_move=True)

        if game.game_over:
            await room.broadcast_game_over()
        else:
            _arm_turn_timer(room)
            await room.broadcast_game_state()
            await _maybe_run_ai_turn(room)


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
    room = room_manager.create_room()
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
    await ws.send_json(
        {
            "type": "room_created",
            "room_code": room.code,
            "player_index": player_index,
            "players": [p["name"] for p in room.players],
            "kind": room.kind,
            "public": room.public,
            "seat_token": room.players[player_index]["token"],
        }
    )
    return room


async def _send_room_joined(ws: WebSocket, room: Room, player_index: int):
    """Tell a player what the waiting room that they entered looks like."""
    await ws.send_json(
        {
            "type": "room_joined",
            "room_code": room.code,
            "player_index": player_index,
            "is_host": player_index == 0,
            "players": [p["name"] for p in room.players],
            "ai_players": [room.players[i]["name"] for i in sorted(room.ai_players)],
            "kind": room.kind,
            "public": room.public,
            "seat_token": room.players[player_index]["token"],
        }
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

    if room is None:
        await _send_error(ws, f"Koodiga {room_code} ei ole ühtegi tuba.", code="room_not_found")
        return None

    seat = room.seat_of(data.get("seat_token"))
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
        await ws.send_json(
            {
                "type": "reconnected",
                "room_code": room.code,
                "player_index": player_index,
                "players": [p["name"] for p in room.players],
                "seat_token": room.players[player_index]["token"],
            }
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
            if room.game.game_over:
                await ws.send_json(serialize_game_over(room.game, room.time_penalties()))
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

    # Names key the challenge and reconnection logic — duplicates would
    # let players act for each other (issue #36)
    if any(p["name"] == player_name for p in room.players):
        await _send_error(
            ws, "See nimi on toas juba kasutusel — vali teine nimi", code="name_taken"
        )
        return None

    player_index = room.add_player(player_name, ws)
    room.cancel_removal()
    await _send_room_joined(ws, room, player_index)
    await _announce_player(room, player_index)
    if room.rematch_open:
        # A player who returns completes the group; a new friend does not
        returned = player_name in room.absent
        if returned:
            room.absent.remove(player_name)
        await _go_on_with_rematch(room, enough=returned and room.connected_count >= 2)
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


async def _start_game(room: Room):
    """Deal the tiles to everybody who has a seat and begin."""
    # Randomize player order
    random.shuffle(room.players)

    room.index_ai_players()

    room.game = GameState(
        num_players=room.player_count,
        wordlist=_shared_wordlist(),
        form_index=_shared_form_index() if room.kind == "forms" else None,
        domino=room.kind == "domino",
    )
    # Overwrite default player names with the ones chosen in the lobby
    for i, player_info in enumerate(room.players):
        room.game.players[i].name = player_info["name"]

    room.init_game_clock(room.player_count)
    room.started = True
    room.started_at = time.time()
    # Nobody waits for them any more, so the invitation on their screen goes
    left_out, room.viewers, room.absent, room.rematch_open = room.viewers, [], [], False
    for viewer in left_out:
        await viewer["ws"].send_json({"type": "rematch", "players": [], "waiting_for": []})
    first_player_name = room.game.players[0].name
    await room.broadcast(
        {
            "type": "game_started",
            "first_player": first_player_name,
        }
    )
    _arm_turn_timer(room)
    await room.broadcast_game_state()
    await _maybe_run_ai_turn(room)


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
            await player["ws"].send_json({**status, "player_index": i, "is_host": i == 0})
    for viewer in room.viewers:
        await viewer["ws"].send_json({**status, "player_index": None, "is_host": False})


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
    # The page offers this to the creator only, and only in the waiting room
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
    existing = sum(
        1
        for i, p in enumerate(room.players)
        if i in room.ai_players and p["name"].startswith(base_name)
    )
    ai_name = base_name if existing == 0 else f"{base_name} {existing + 1}"

    await _announce_player(room, room.add_ai_player(ai_name, difficulty))


async def _handle_place_tile(ws: WebSocket, room: Room, data: Dict[str, Any]):
    """Place a tile on the board."""
    game = room.game
    if game is None or game.game_over:
        await _send_error(ws, _ERR_NO_GAME)
        return

    player_index = room.get_player_index(ws)
    if player_index != game.current_player_idx:
        await _send_error(ws, _ERR_NOT_YOUR_TURN)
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

    if room.force_pending:
        await _send_error(ws, _ERR_AWAITING_FORCE_ACKS)
        return

    success = game.place_tile(row, col, tile_idx, designated_letter=designated_letter)
    if not success:
        is_taken = game.board[row][col] is not None
        await _send_error(ws, _ERR_SQUARE_TAKEN if is_taken else _ERR_PAIR_ROOM)
        return
    room.clear_challenge()  # Next player is acting, challenge window closed

    game.validate_current_placement()
    await room.broadcast_game_state()


async def _handle_place_supply_tile(ws: WebSocket, room: Room, data: Dict[str, Any]):
    """Place one of the foreign letters that lie beside the board of a form game."""
    game = room.game
    if game is None or game.game_over:
        await _send_error(ws, _ERR_NO_GAME)
        return
    if room.get_player_index(ws) != game.current_player_idx:
        await _send_error(ws, _ERR_NOT_YOUR_TURN)
        return

    pos = _get_board_position(game, data)
    letter = data.get("letter")
    if pos is None or not isinstance(letter, str) or letter not in FOREIGN_LETTERS:
        await _send_bad_request(ws, "Missing or invalid row, col, or letter")
        return
    if room.force_pending:
        await _send_error(ws, _ERR_AWAITING_FORCE_ACKS)
        return

    if not game.place_supply_tile(*pos, letter):
        await _send_error(ws, _ERR_SQUARE_TAKEN if game.board[pos[0]][pos[1]] else _ERR_SUPPLY)
        return
    room.clear_challenge()  # as with every first tile of a turn

    game.validate_current_placement()
    await room.broadcast_game_state()


async def _handle_remove_tile(ws: WebSocket, room: Room, data: Dict[str, Any]):
    """Remove a previously placed tile from the board."""
    game = room.game
    if game is None or game.game_over:
        await _send_error(ws, _ERR_NO_GAME)
        return

    player_index = room.get_player_index(ws)
    if player_index != game.current_player_idx:
        await _send_error(ws, _ERR_NOT_YOUR_TURN)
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


async def _refuse_move(ws: WebSocket, room: Room, refusal: Refusal):
    """Tell the player why the move is not allowed. The tiles stay on the board."""
    unknown = room.game.word_validator.unknown_words
    if refusal is Refusal.UNKNOWN_WORDS:
        _log_words(room, "refused", unknown)
    await ws.send_json(
        {
            "type": "move_refused",
            "reason": refusal.value,
            "words": [word.upper() for word in unknown],
        }
    )


def _log_words(room: Room, outcome: str, words: List[str]):
    """Log each word at most once per game and outcome, however often it is tried."""
    new = [word for word in words if (outcome, word) not in room.logged_words]
    if new:
        room.logged_words.update((outcome, word) for word in new)
        word_log.add(outcome, new)


async def _handle_recall_tiles(ws: WebSocket, room: Room):
    """Return all tiles placed this turn to the player's rack."""
    game = room.game
    if game is None or game.game_over:
        await _send_error(ws, _ERR_NO_GAME)
        return
    if room.get_player_index(ws) != game.current_player_idx:
        await _send_error(ws, _ERR_NOT_YOUR_TURN)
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
    game = room.game
    if game is None or game.game_over:
        await _send_error(ws, _ERR_NO_GAME)
        return
    if room.get_player_index(ws) != game.current_player_idx:
        await _send_error(ws, _ERR_NOT_YOUR_TURN)
        return
    if room.force_pending:
        await _send_error(ws, _ERR_AWAITING_FORCE_ACKS)
        return
    if not room.hints:
        await _send_error(ws, _ERR_NO_HINTS)
        return

    _take_back_tiles(game)
    if room.turn_hint is None:
        turn = len(room.move_history)
        # A blank is worth keeping, and each one makes the search ten times longer
        for max_blanks in range(game.current_player.rack.count("_") + 1):
            move = await _choose_move(room, "easy", max_blanks)
            if room.game is not game or game.game_over or len(room.move_history) != turn:
                return  # the time ran out meanwhile, and the turn is over
            if move is not None:
                break
        room.turn_hint = [move] if move is not None else []

    if room.turn_hint:
        room.clear_challenge()  # as with every first tile of a turn
        _lay_tiles(game, room.turn_hint[0])
    await room.broadcast_game_state()
    if not room.turn_hint:
        await ws.send_json({"type": "no_hint"})


async def _do_commit(ws: WebSocket, room: Room, force: bool = False, claim: Any = None):
    """Shared commit logic for normal and forced commits.

    *claim* is the field that the player claims in a form game. A forced move
    has none: it holds a word that nobody knows, and so nobody knows its form.
    """
    game = room.game
    if game is None or game.game_over:
        await _send_error(ws, _ERR_NO_GAME)
        return

    player_index = room.get_player_index(ws)
    if player_index != game.current_player_idx:
        await _send_error(ws, _ERR_NOT_YOUR_TURN)
        return

    if game.current_turn_tiles:
        game.validate_current_placement()
        refusal = game.word_validator.refusal
        if refusal is not None and not (force and refusal is Refusal.UNKNOWN_WORDS):
            await _refuse_move(ws, room, refusal)
            return

    offer = None
    if claim is not None:
        offer = next((offer for offer in game.form_offers() if offer.field == claim), None)
        if offer is None:
            await _send_bad_request(ws, "The move does not offer this field")
            return

    room.forced_unknown_words = list(game.word_validator.unknown_words)
    player_name = game.players[player_index].name
    described = _describe_move(game, force, offer)

    # Save snapshot for potential challenge undo
    room.save_snapshot(player_name)

    success = game.commit_turn(force=force, defer_draw=True, claim=claim)
    if not success:
        room.clear_challenge()
        await _send_error(ws, _ERR_NO_TILES_PLACED)
        return

    room.record_move({**described, "challengeable": True})

    # Post move to chat with score breakdown
    await _announce(room, f"{player_name}: {_score_text(described)}", about_move=True)
    if force:
        forced_words = ", ".join(room.forced_unknown_words).upper()
        notice = f"Sõna {forced_words} ei ole sõnastikus — vajab teiste mängijate heakskiitu."
        await _announce(room, notice)
        room.set_force_ack_required(player_name)

    if game.game_over:
        await room.broadcast_game_over()
    else:
        _arm_turn_timer(room)
        await room.broadcast_game_state()
        await _maybe_run_ai_turn(room)


async def _handle_commit_turn(ws: WebSocket, room: Room, data: Optional[Dict[str, Any]] = None):
    """Commit the current turn if all words are valid."""
    await _do_commit(ws, room, claim=(data or {}).get("claim"))


def _has_human_opponent(room: Room, player_index: Optional[int]) -> bool:
    """Whether any player other than *player_index* is human."""
    return any(i != player_index and i not in room.ai_players for i in range(len(room.players)))


async def _handle_force_commit(ws: WebSocket, room: Room):
    """Force-commit the current turn, bypassing word validation.

    Forced words need human approval; with no human opponents the
    approval set would be empty and any garbage word would commit
    unopposed, so force-commit is rejected outright (see issue #37).
    """
    if not _has_human_opponent(room, room.get_player_index(ws)):
        await _send_error(ws, _ERR_AGAINST_AI_ONLY)
        return
    await _do_commit(ws, room, force=True)


async def _handle_pass_turn(ws: WebSocket, room: Room):
    """Pass (forfeit) the current turn."""
    game = room.game
    if game is None or game.game_over:
        await _send_error(ws, _ERR_NO_GAME)
        return

    player_index = room.get_player_index(ws)
    if player_index != game.current_player_idx:
        await _send_error(ws, _ERR_NOT_YOUR_TURN)
        return

    if room.force_pending:
        await _send_error(ws, _ERR_AWAITING_FORCE_ACKS)
        return

    player_name = game.players[player_index].name
    room.clear_challenge()
    game.next_player()

    room.record_move(
        {
            "action": "pass",
            "player_name": player_name,
        }
    )

    await _announce(room, f"{player_name} jättis käigu vahele.", about_move=True)

    if game.game_over:
        await room.broadcast_game_over()
    else:
        _arm_turn_timer(room)
        await room.broadcast_game_state()
        await _maybe_run_ai_turn(room)


def _exchanged(game: GameState, count: int) -> str:
    """What was exchanged; a tile of Doomino can hold two letters."""
    if game.kind == "domino":
        return "ühe klotsi" if count == 1 else f"{count} klotsi"
    return "ühe tähe" if count == 1 else f"{count} tähte"


async def _handle_exchange_tiles(ws: WebSocket, room: Room, data: Dict[str, Any]):
    """Exchange selected tiles with the bag."""
    game = room.game
    if game is None or game.game_over:
        await _send_error(ws, _ERR_NO_GAME)
        return

    player_index = room.get_player_index(ws)
    if player_index != game.current_player_idx:
        await _send_error(ws, _ERR_NOT_YOUR_TURN)
        return

    tile_indices = data.get("tile_indices")
    if (
        not isinstance(tile_indices, list)
        or len(tile_indices) > (sum(RACK.values()) if game.kind == "domino" else RACK_SIZE)
        or not all(isinstance(i, int) and not isinstance(i, bool) for i in tile_indices)
    ):
        await _send_bad_request(ws, "Missing or invalid tile_indices")
        return

    if room.force_pending:
        await _send_error(ws, _ERR_AWAITING_FORCE_ACKS)
        return

    if not game.can_exchange(tile_indices):
        is_domino = game.kind == "domino"
        await _send_error(ws, _ERR_BAG_LACKS_SORT if is_domino else _ERR_BAG_TOO_EMPTY)
        return

    player_name = game.players[player_index].name
    count = len(tile_indices)
    room.clear_challenge()
    game.exchange_tiles(tile_indices)

    room.record_move(
        {
            "action": "exchange",
            "player_name": player_name,
            "tile_count": count,
        }
    )

    await _announce(
        room,
        f"{player_name} vahetas {_exchanged(game, count)}.",
        about_move=True,
    )

    _arm_turn_timer(room)
    await room.broadcast_game_state()
    await _maybe_run_ai_turn(room)


async def _handle_designate_blank(ws: WebSocket, room: Room, data: Dict[str, Any]):
    """Designate a letter for a blank tile already placed on the board.

    This is handled during ``place_tile`` via the ``designated_letter`` field,
    but this action allows retroactive designation if needed by a client.
    """
    game = room.game
    if game is None or game.game_over:
        await _send_error(ws, _ERR_NO_GAME)
        return

    player_index = room.get_player_index(ws)
    if player_index != game.current_player_idx:
        await _send_error(ws, _ERR_NOT_YOUR_TURN)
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

    if room.game is not None:
        player_name = room.game.players[player_index].name
    else:
        player_name = room.players[player_index]["name"]

    text = data.get("text")
    if not isinstance(text, str):
        return
    text = text[:_MAX_CHAT_LENGTH]
    if not text.strip():
        return

    await room.broadcast(
        {
            "type": "chat",
            "player_name": player_name,
            "text": text,
        }
    )


async def _handle_force_ack(ws: WebSocket, room: Room):
    """Acknowledge a forced word — player approves it."""
    player_index = room.get_player_index(ws)
    if player_index is None:
        return
    # Only players whose approval is actually required, once each
    if player_index not in room._force_required_acks or player_index in room._force_acks:
        return
    player_name = room.players[player_index]["name"]

    all_acked = room.add_force_ack(player_index)

    await _announce(room, f"{player_name} kiitis sõna heaks.")

    # While a challenge against this word is pending, keep the snapshot —
    # clearing it here would make a later challenge-accept silently fail
    # (issue #36). The challenge resolution or the next player's action
    # finishes the cleanup.
    if all_acked and room._challenge_pending is None:
        await _resume_after_approval(room)
    else:
        await room.broadcast_game_state()


async def _resume_after_approval(room: Room):
    """Everybody approved the forced word and no challenge is open: play on."""
    _log_words(room, "approved", room.forced_unknown_words)
    room.clear_challenge(force_check=False)
    await room.broadcast({"type": "force_approved"})
    _arm_turn_timer(room)
    await room.broadcast_game_state()
    await _maybe_run_ai_turn(room)


async def _settle_dropped_challenge(room: Room):
    """The word stands after a challenge. Go on, or ask for the approvals that still lack.

    An approval that arrived while the challenge was open could not resume the
    game (see _handle_force_ack), so without this nobody would.
    """
    if room._force_required_acks and not room.force_pending:
        await _resume_after_approval(room)
    else:
        await room.broadcast_game_state()


async def _handle_challenge(ws: WebSocket, room: Room):
    """A player challenges the last committed word.

    The challenged person is asked to take the move back. A computer has
    nobody to ask, so its move goes at once.
    """
    game = room.game
    if game is None or game.game_over:
        await _send_error(ws, _ERR_NO_GAME)
        return

    if room._challengeable_player is None or room._pre_commit_snapshot is None:
        await _send_error(ws, _ERR_NOT_CHALLENGEABLE)
        return

    challenger_index = room.get_player_index(ws)
    if challenger_index is None:
        await _send_error(ws, _ERR_NOT_IN_ROOM)
        return
    challenger_name = room.players[challenger_index]["name"]

    # Can't challenge your own move
    if challenger_name == room._challengeable_player:
        await _send_error(ws, _ERR_OWN_MOVE)
        return

    # Already a pending challenge
    if room._challenge_pending is not None:
        await _send_error(ws, _ERR_CHALLENGE_PENDING)
        return

    if room._challengeable_player in room.computer_names:
        words = [entry["word"].lower() for entry in room.move_history[-1]["words"]]
        room.challenged_words.update(words)
        _log_words(room, "challenged", words)
        await _take_move_back(room, challenger_name, room._challengeable_player)
        return

    room._challenge_pending = {
        "challenger": challenger_name,
        "challenged": room._challengeable_player,
    }

    await room.broadcast(
        {
            "type": "challenge",
            "challenger": challenger_name,
            "challenged": room._challengeable_player,
        }
    )
    await _announce(
        room, f"{challenger_name} vaidlustab mängija {room._challengeable_player} käigu."
    )


async def _handle_challenge_accept(ws: WebSocket, room: Room):
    """The challenged player accepts — undo their last move."""
    if room._challenge_pending is None:
        await _send_error(ws, _ERR_CHALLENGE_OVER)
        return

    player_index = room.get_player_index(ws)
    if player_index is None:
        await _send_error(ws, _ERR_NOT_IN_ROOM)
        return
    player_name = room.players[player_index]["name"]

    if player_name != room._challenge_pending["challenged"]:
        await _send_error(ws, _ERR_NOT_CHALLENGED)
        return

    challenger = room._challenge_pending["challenger"]
    challenged = room._challenge_pending["challenged"]

    if room._pre_commit_snapshot is None:
        await _send_error(ws, _ERR_CANNOT_UNDO)
        return
    await _take_move_back(room, challenger, challenged)


async def _take_move_back(room: Room, challenger: str, challenged: str):
    """Undo the last move and let the one who made it play again."""
    room.restore_snapshot()
    room.record_move(
        {
            "action": "challenge_accepted",
            "challenger": challenger,
            "challenged": challenged,
        }
    )

    await room.broadcast(
        {
            "type": "challenge_resolved",
            "result": "accepted",
            "challenger": challenger,
            "challenged": challenged,
        }
    )
    await _announce(room, f"{challenged} võttis käigu tagasi.", about_move=True)
    _arm_turn_timer(room)
    await room.broadcast_game_state()
    await _maybe_run_ai_turn(room)


async def _handle_challenge_refuse(ws: WebSocket, room: Room):
    """The challenged player refuses — game continues as-is."""
    if room._challenge_pending is None:
        await _send_error(ws, _ERR_CHALLENGE_OVER)
        return

    player_index = room.get_player_index(ws)
    if player_index is None:
        await _send_error(ws, _ERR_NOT_IN_ROOM)
        return
    player_name = room.players[player_index]["name"]

    if player_name != room._challenge_pending["challenged"]:
        await _send_error(ws, _ERR_NOT_CHALLENGED)
        return

    challenger = room._challenge_pending["challenger"]
    challenged = room._challenge_pending["challenged"]

    # Clear the pending challenge but keep the snapshot — others can still challenge
    room._challenge_pending = None

    await room.broadcast(
        {
            "type": "challenge_resolved",
            "result": "refused",
            "challenger": challenger,
            "challenged": challenged,
        }
    )
    await _announce(room, f"{challenged} keeldus käiku tagasi võtmast.")
    await _settle_dropped_challenge(room)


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
    index = room.get_player_index(ws)
    if index is not None:
        name = room.players[index]["name"]
        room.remove_player(ws)
        if not on_purpose:
            # Most likely the phone sleeps or shows another app. The client
            # returns by itself, so the others go on waiting for this player.
            room.absent.append(name)
    room.remove_viewer(ws)
    # Two people who want to play need no further tap. One person alone with
    # the computers may prefer to invite somebody else.
    await _go_on_with_rematch(room, enough=room.connected_count >= 2)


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
            # A pending challenge against this player would wedge — only
            # they can accept/refuse (issue #36). Drop it; the word stands.
            pending = room._challenge_pending
            if pending and pending.get("challenged") == player_name:
                room._challenge_pending = None
                await room.broadcast(
                    {
                        "type": "challenge_resolved",
                        "result": "dropped",
                        "challenger": pending.get("challenger"),
                        "challenged": player_name,
                    }
                )
                await _announce(
                    room,
                    f"{player_name} katkestas ühenduse — " "vaidlustus tühistati, sõna jäi lauale.",
                )
                await _settle_dropped_challenge(room)
    elif room.get_player_index(ws) == 0:
        # The host keeps the seat: they often leave the page to send the code
        # to a friend, and nobody else can start the game.
        room.disconnect_player(ws)
    elif room.remove_player(ws) is not None:
        await room.broadcast(
            {
                "type": "player_left",
                "player_count": room.player_count,
                "players": [p["name"] for p in room.players],
            }
        )
    if room.connected_count == 0 and not room.viewers:
        _put_empty_room_on_hold(room)


def _put_empty_room_on_hold(room: Room):
    """Stop the time in a room that everybody left, and remove it if nobody returns."""
    room.cancel_turn_timer()
    room.stop_clock()
    if room.game is not None and room.game.game_over:
        room_manager.remove_room(room.code)
        return
    seconds = _EMPTY_GAME_SECONDS if room.started else _EMPTY_WAITING_SECONDS
    room.schedule_removal(seconds, lambda: room_manager.remove_room(room.code))


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    """Main WebSocket endpoint. Clients send JSON actions, receive JSON events.

    A malformed or malicious message must never take down the connection
    loop with the player slot still attached: handler errors are caught and
    answered with an error frame, and slot cleanup runs on every exit path.
    """
    await ws.accept()
    room: Room | None = None

    try:
        while True:
            try:
                data = await ws.receive_json()
            except WebSocketDisconnect:
                raise
            except Exception:
                # Not JSON / binary frame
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
