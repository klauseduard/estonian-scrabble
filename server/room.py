"""Room management for multiplayer Scrabble over WebSockets."""

import asyncio
import itertools
import logging
import random
import secrets
import string
import time
from collections import Counter
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from fastapi import WebSocket, WebSocketDisconnect

from game.ai_player import Move
from game.state import GameState

from . import limits
from .open_move import OpenMove
from .serialization import serialize_game_over, serialize_game_state

logger = logging.getLogger(__name__)


async def send(ws: WebSocket, message: Dict[str, Any]):
    """Send to one player, and let a dead connection be.

    A connection can die before the server hears about it. The receive loop
    of that player then cleans up; here it must not stop the message to the
    others or the computer's turn that caused it.
    """
    try:
        await ws.send_json(message)
    except (WebSocketDisconnect, RuntimeError) as e:
        logger.info("Message to a closed connection dropped: %r", e)


def _generate_room_code(length: int = 4) -> str:
    """Generate a random uppercase room code."""
    return "".join(random.choices(string.ascii_uppercase, k=length))


# What Room.snapshot leaves out: running tasks and the times of this process, the
# game, which has a snapshot of its own, and whose room it is, which nobody
# needs to know later
_NOT_IN_SNAPSHOT = frozenset(
    {
        "address",
        "game",
        "viewers",
        "_removal_task",
        "_turn_timer_task",
        "_turn_deadline",
        "_clock_running_for",
        "_clock_started_at",
        "_tiles_lie_at",
    }
)


# Beyond the limit of a chess clock, each started step of so many seconds costs a point
SECONDS_PER_POINT = 6


def lay_seconds(tiles: int) -> float:
    """So long the pages of the others need to lay a move tile by tile (web/js/laying.js)."""
    return 1.0 + 0.3 * (tiles - 1)


class Room:
    """A single game room holding a WebSocket connection per player.

    During a game, disconnected players have ``ws`` set to ``None`` so their
    slot (and rack) is preserved for reconnection.
    """

    def __init__(self, room_code: str, address: Optional[str] = None):
        self.code: str = room_code
        self.address = address  # of whoever created it (limits.address_of), only to count rooms
        # Each entry: {"name": str, "ws": WebSocket | None, "difficulty": str | None}.
        # A person's entry also has the "token" that opens this seat again.
        self.players: List[Dict[str, Any]] = []
        self.game: Optional[GameState] = None
        self.started: bool = False
        self.created_at: float = time.time()
        self.started_at: Optional[float] = None
        self.last_move_at: Optional[float] = None
        self.empty_since: Optional[float] = None  # set while nobody is connected
        self.last_move: Optional[Dict[str, Any]] = None
        self.move_history: List[Dict[str, Any]] = []
        # Between a finished game and the next one in this room, the people who
        # have pressed "Mängi uuesti" hold the seats. The viewers still look at the
        # result. The absent lost the connection; one who "watches" was a viewer.
        self.rematch_open: bool = False
        self.viewers: List[Dict[str, Any]] = []
        self.absent: List[Dict[str, Any]] = []
        # Who left the waiting room lately; the first page offers them the way back
        self.former_tokens: List[str] = []
        self.host_lost_at: float = 0.0  # when the connection of the host was lost last
        self.public: bool = False  # visible in lobby for strangers to join
        # "classic", "forms" (game/form_card.py) or "domino" (game/domino.py)
        self.kind: str = "classic"
        self.hints: bool = True  # whether the button "Vihje" helps the players
        # The hint of this turn, once somebody asked: None before that, and a
        # list with the move, or an empty one when no word can be laid
        self.turn_hint: Optional[List[Move]] = None
        # Optional per-turn time limit in seconds (issue #38); None = untimed
        self.turn_time_limit: Optional[float] = None
        self._turn_timer_task: Optional[Any] = None  # asyncio.Task
        self._turn_deadline: Optional[float] = None  # of time.monotonic
        self._turn_time_left: Optional[int] = None  # of a turn that a challenge interrupted
        # Optional chess clock (issue #39): total seconds per player.
        # clock_remaining may go negative — overtime costs
        # points at the end of the game (time_penalties).
        self.game_time_limit: Optional[int] = None
        self.clock_remaining: List[float] = []
        self._clock_running_for: Optional[int] = None
        self._clock_started_at: Optional[float] = None
        # When the last tile of the last move lies on the boards of the others. The
        # next player cannot think about it earlier, so their time begins then.
        self._tiles_lie_at: float = 0.0
        # AI player tracking — indices of players controlled by the AI engine
        self.ai_players: Set[int] = set()
        # The last move, until the next player acts; None once it cannot be taken back
        self.open_move: Optional[OpenMove] = None
        # Words of this game that the word log already holds
        self.logged_words: Set[Tuple[str, str]] = set()
        # Words of the computer that the player challenged; it leaves them alone in this game
        self.challenged_words: Set[str] = set()
        self._removal_task: Optional[Any] = None  # asyncio.Task, set while nobody is connected

    def snapshot(self) -> Dict[str, Any]:
        """The state of a room that nobody is connected to, without its game.

        It holds every attribute that is not excluded by name, so that a new
        one cannot be forgotten.
        """
        state = {k: v for k, v in vars(self).items() if k not in _NOT_IN_SNAPSHOT}
        for seats in ("players", "absent"):
            state[seats] = [{**person, "ws": None} for person in state[seats]]
        return state

    def restore(self, snapshot: Dict[str, Any]):
        """Take the state of a snapshot over, in a new room of the same code."""
        if snapshot.keys() != self.snapshot().keys():
            raise ValueError("the room has other fields in this version")
        vars(self).update(snapshot)

    @property
    def is_finished(self) -> bool:
        """Whether the players look at the result and nobody has asked for another game yet."""
        return self.game is not None and self.game.game_over

    @property
    def everybody_left(self) -> bool:
        """Whether each person pressed "Lahku", so that none of them comes back."""
        return all(self.players[i].get("left") for i in self.people)

    @property
    def player_count(self) -> int:
        """Total player slots (including disconnected)."""
        return len(self.players)

    @property
    def connected_count(self) -> int:
        """Number of human players currently connected (excludes AI)."""
        return sum(
            1
            for i, p in enumerate(self.players)
            if p["ws"] is not None and i not in self.ai_players
        )

    @property
    def people(self) -> Set[int]:
        """The seats of the persons, whether connected or not."""
        return set(range(len(self.players))) - self.ai_players

    def approvers(self, author: int) -> Set[int]:
        """Whose approval a word needs: all people but its author and who left the game.

        A lost connection is waited for, because most of them come back.
        """
        return {i for i in self.people if i != author and not self.players[i].get("left")}

    @property
    def one_human(self) -> bool:
        """Whether a single person plays, against one or more computers."""
        return len(self.people) == 1

    def add_player(self, name: str, ws: WebSocket) -> int:
        """Seat a player after the people and before the computers. Return the index."""
        index = len(self.players) - len(self.ai_players)
        self.players.insert(index, {"name": name, "ws": ws, "token": secrets.token_urlsafe(16)})
        self.index_ai_players()
        return index

    def add_ai_player(self, name: str, difficulty: str = "medium") -> int:
        """Add an AI player (no WebSocket connection) and return their index."""
        index = len(self.players)
        self.players.append({"name": name, "ws": None, "difficulty": difficulty})
        self.ai_players.add(index)
        return index

    def disconnect_player(self, ws: WebSocket) -> Optional[int]:
        """Mark a player as disconnected (preserve slot). Return index or None."""
        for i, player in enumerate(self.players):
            if player["ws"] is ws:
                player["ws"] = None
                return i
        return None

    def remove_player(self, ws: WebSocket) -> Optional[int]:
        """Remove a player entirely (pre-game only). Return index or None."""
        index = self.get_player_index(ws)
        if index is not None:
            self.free_seat(index)
        return index

    def free_seat(self, index: int) -> str:
        """Remove the person of this seat (pre-game only). Return the name."""
        person = self.players.pop(index)
        self.former_tokens = [*self.former_tokens, person["token"]][-8:]
        self.index_ai_players()
        return person["name"]

    def may_return(self, token: Any) -> bool:
        """Whether this is the token of somebody who left the waiting room and can join again."""
        return not self.started and self.player_count < 4 and token in self.former_tokens

    def index_ai_players(self):
        """Find the computer players again after the seats changed."""
        self.ai_players = {i for i, p in enumerate(self.players) if p.get("difficulty") is not None}

    def open_rematch(self):
        """Turn the finished game into a waiting room with the same computers.

        Its people become viewers, and each takes a seat with seat_viewer. Who
        was not connected at the end is not waited for.
        """
        people = [p for i, p in enumerate(self.players) if i not in self.ai_players]
        self.rematch_open = True
        self.viewers = [{**p, "watches": True} for p in people if p["ws"] is not None]
        self.absent = []
        self.players = [p for i, p in enumerate(self.players) if i in self.ai_players]
        self.index_ai_players()
        self.cancel_turn_timer()
        self.open_move = None
        self.game = None
        self.started = False
        self.started_at = None
        self.last_move_at = None
        self.last_move = None
        self.move_history = []
        self.turn_hint = None
        self.clock_remaining = []
        self.logged_words.clear()
        self.challenged_words.clear()

    def seat_viewer(self, ws: WebSocket) -> int:
        """Give a viewer a seat in the next game. Return the index."""
        viewer = next(v for v in self.viewers if v["ws"] is ws)
        self.viewers.remove(viewer)
        return self.add_player(viewer["name"], ws)

    @property
    def missing_for_rematch(self) -> List[str]:
        """Whom the people in the seats still wait for."""
        return [person["name"] for person in self.viewers + self.absent]

    def is_viewer(self, ws: WebSocket) -> bool:
        """Whether this connection still looks at the result of the last game."""
        return any(v["ws"] is ws for v in self.viewers)

    def remove_viewer(self, ws: WebSocket):
        """Forget a viewer who left."""
        self.viewers = [v for v in self.viewers if v["ws"] is not ws]

    @property
    def host_starts(self) -> bool:
        """Whether nobody is missing between two games, so that the first player has to start.

        That stays so while somebody who already sat there is away for a moment.
        """
        return not self.viewers and all(p.get("host_starts") for p in self.absent)

    def set_absent(self, ws: WebSocket):
        """Wait for somebody who lost the connection between two games."""
        host_starts = self.host_starts
        person = next(p for p in self.players + self.viewers if p["ws"] is ws)
        self.remove_viewer(ws)
        self.remove_player(ws)
        self.absent.append({**person, "ws": None, "host_starts": host_starts})

    def reconnect_player(self, name: str, ws: WebSocket) -> Optional[int]:
        """Reconnect a disconnected player by name. Return index or None."""
        index = self._free_seat(name)
        if index is not None:
            self.players[index].update(ws=ws, left=False)
        return index

    def _free_seat(self, name: str) -> Optional[int]:
        """The seat of the disconnected person of this name, in upper or lower case."""
        return next(
            (
                i
                for i in sorted(self.people)
                if self.players[i]["ws"] is None
                and self.players[i]["name"].casefold() == name.casefold()
            ),
            None,
        )

    def seat_of(self, token: Any) -> Optional[int]:
        """The seat that this token opens, whether its player is connected or not."""
        if not isinstance(token, str) or not token:
            return None
        return next((i for i, p in enumerate(self.players) if p.get("token") == token), None)

    async def move_seat(self, index: int, ws: WebSocket):
        """Give the seat to a new connection of the same player, who proved it with the token.

        The old connection may be a page that is still open, or one that is
        dead without the server knowing it yet.
        """
        player = self.players[index]
        old = player["ws"]
        player.update(ws=ws, left=False)
        if old is not None:
            await send(old, {"type": "seat_moved"})

    def is_name_taken(self, name: str) -> bool:
        """Whether somebody here has this name, in upper or lower case.

        That includes who saw the last game and can still take a seat. Players
        are told apart by their seats, but people tell each other apart by the
        names, and some return to a game with nothing but the name.
        """
        others = self.players + self.viewers + self.absent
        return name.casefold() in {other["name"].casefold() for other in others}

    def free_computer_name(self, base: str) -> str:
        """*base*, or with the first number that makes it a name of its own."""
        candidates = itertools.chain([base], (f"{base} {n}" for n in itertools.count(2)))
        return next(name for name in candidates if not self.is_name_taken(name))

    def take_missing(self, token: Any) -> Optional[Dict[str, Any]]:
        """Who returns with this token between two games. The room then no longer waits for them.

        A viewer may still have a connection here, dead without the server knowing it yet.
        """
        for missing in (self.absent, self.viewers):
            for person in missing:
                if token and person["token"] == token:
                    missing.remove(person)
                    return person
        return None

    def return_viewer(self, token: Any, ws: WebSocket) -> Optional[Dict[str, Any]]:
        """Let somebody who had not asked for another game look at the result again."""
        if not any(p.get("watches") and p["token"] == token for p in self.absent + self.viewers):
            return None
        viewer = {**self.take_missing(token), "ws": ws}
        self.viewers.append(viewer)
        return viewer

    @property
    def names_away(self) -> List[str]:
        """The people whose seats wait for their return."""
        return [
            p["name"]
            for i, p in enumerate(self.players)
            if p["ws"] is None and i not in self.ai_players
        ]

    def get_player_index(self, ws: WebSocket) -> Optional[int]:
        """Return the index of the player associated with the given WebSocket."""
        for i, player in enumerate(self.players):
            if player["ws"] is ws:
                return i
        return None

    def has_disconnected_player(self, name: str) -> bool:
        """Check if a human player with this name is disconnected and can reconnect."""
        return self._free_seat(name) is not None

    def schedule_removal(
        self, seconds: float, remove: Callable[[], None], since: Optional[float] = None
    ):
        """Call *remove* after *seconds*, unless somebody returns before that.

        *since* tells when the last player left, if that was before a restart.
        """
        self.cancel_removal()
        self.empty_since = since or time.time()

        async def wait():
            await asyncio.sleep(seconds)
            remove()

        self._removal_task = asyncio.ensure_future(wait())

    def cancel_removal(self):
        """Keep the room: a player is back."""
        self.empty_since = None
        if self._removal_task is not None:
            self._removal_task.cancel()
            self._removal_task = None

    @property
    def game_waits(self) -> bool:
        """Whether somebody has to answer about the last move before the game goes on.

        Until then no computer plays and no time runs.
        """
        return self.open_move is not None and self.open_move.unsettled

    def must_wait(self, player: int) -> bool:
        """Whether this player may not act for that reason.

        A challenger may: playing on gives the challenge up.
        """
        if not self.game_waits:
            return False
        return bool(self.open_move.awaits) or self.open_move.challenger != player

    def settle_last_move(self):
        """The last move stands for good. To be called once the next player has acted."""
        self.open_move = None
        self.game.settle_move()

    def take_last_move_back(self):
        """Undo the last move; its tiles lie on the board again as those of the turn."""
        self.game.restore(self.open_move.before)
        self.open_move = None

    def record_move(self, move: Dict[str, Any]):
        """Set the last move and append it to the game's move history.

        This ends the turn, and with it the hint and the time. The mark stays also when the
        player took the word back and played something else.
        """
        if self.turn_hint:
            move["hint"] = True
        self.turn_hint = None
        self.cancel_turn_timer()
        self._turn_time_left = None
        self.last_move = move
        self.last_move_at = time.time()
        self.move_history.append(move)
        if move["action"] == "word":
            # Several computers in a row: the pages lay one move after the other
            begin = max(time.monotonic(), self._tiles_lie_at)
            self._tiles_lie_at = begin + lay_seconds(len(move["tiles"]))

    def seconds_until_start(self) -> float:
        """How long the time of the current player still waits for the last tile to lie."""
        if self.game is not None and self.game.current_player_idx in self.ai_players:
            return 0.0  # the computer thinks at once
        return max(0.0, self._tiles_lie_at - time.monotonic())

    def turn_time_remaining(self) -> Optional[int]:
        """Seconds left on the current turn's timer, or None if untimed."""
        if self._turn_deadline is None:
            return None
        left = self._turn_deadline - time.monotonic() - self.seconds_until_start()
        return max(0, int(round(left)))

    def hold_turn_timer(self):
        """Stop the time of this turn, and remember what is left of it."""
        left = self.turn_time_remaining()
        if left is not None:
            self._turn_time_left = left
        self.cancel_turn_timer()

    def take_turn_time(self) -> float:
        """The time for this turn: all of it, or what a challenge has left."""
        left, self._turn_time_left = self._turn_time_left, None
        return self.turn_time_limit if left is None else left

    def cancel_turn_timer(self):
        """Cancel any running turn timer."""
        if self._turn_timer_task is not None:
            self._turn_timer_task.cancel()
            self._turn_timer_task = None
        self._turn_deadline = None

    # ---- Chess clock (issue #39) ----

    def init_game_clock(self, num_players: int):
        """Give every player their full time budget at game start."""
        if self.game_time_limit:
            self.clock_remaining = [float(self.game_time_limit)] * num_players

    def start_clock(self, player_idx: int):
        """Start the given player's clock (stopping whichever was running)."""
        self.stop_clock()
        self._clock_running_for = player_idx
        self._clock_started_at = time.monotonic() + self.seconds_until_start()

    def _clock_elapsed(self) -> float:
        """What the running clock has used; nothing while it waits for the last tile."""
        return max(0.0, time.monotonic() - self._clock_started_at)

    def stop_clock(self):
        """Stop the running clock and deduct the elapsed time."""
        if self._clock_running_for is None:
            return
        self.clock_remaining[self._clock_running_for] -= self._clock_elapsed()
        self._clock_running_for = None
        self._clock_started_at = None

    def clock_snapshot(self) -> Optional[Dict[str, Any]]:
        """Live per-player clock state for the game_state payload."""
        if not self.game_time_limit or not self.clock_remaining:
            return None
        remaining = list(self.clock_remaining)
        if self._clock_running_for is not None:
            remaining[self._clock_running_for] -= self._clock_elapsed()
        return {
            "remaining": [int(round(r)) for r in remaining],
            "running_for": self._clock_running_for,
            "limit": self.game_time_limit,
        }

    def time_penalties(self) -> Optional[List[int]]:
        """What the overtime costs at the end of the game, for each player.

        Tournaments take 10 points for each started minute, because people count
        there. The rate is the same here, but in steps of one point, so a single
        second does not cost ten. The page shows whole seconds and counts from
        them (pointsLost in web/js/clock.js), so this does too.
        """
        if not self.game_time_limit or not self.clock_remaining:
            return None
        self.stop_clock()
        overtime = (max(0, -int(round(left))) for left in self.clock_remaining)
        return [-(-seconds // SECONDS_PER_POINT) for seconds in overtime]

    async def broadcast(self, message: Dict[str, Any], exclude: Optional[WebSocket] = None):
        """Send a JSON message to all connected players, optionally excluding one."""
        for player in self.players:
            ws = player["ws"]
            if ws is not None and ws is not exclude:
                await send(ws, message)

    async def broadcast_game_state(self):
        """Send each player a personalised game-state snapshot (own rack only)."""
        if self.game is None:
            return
        for i, player in enumerate(self.players):
            if player["ws"] is not None:
                await self.send_game_state(i)

    async def send_game_state(self, i: int):
        """Send player *i* everything the client needs to draw the game from nothing.

        A client that has just reloaded knows nothing else, so whatever a
        player can be asked to do must be in here and not only in an event.
        """
        last_move = self.last_move
        if last_move is not None and last_move.get("challengeable"):
            # Until the next player acts; the record of the move itself stays as it is
            move = self.open_move
            may = move is not None and move.may_be_challenged_by(i)
            last_move = {**last_move, "challengeable": may}
        state = serialize_game_state(self.game, i, last_move=last_move)
        state["your_player_index"] = i
        state["move_history"] = self.move_history
        state["ai_players"] = sorted(self.ai_players)
        state["turn_time_limit"] = self.turn_time_limit
        state["turn_time_remaining"] = self.turn_time_remaining()
        state["game_clock"] = self.clock_snapshot()
        state["clock_waits"] = round(self.seconds_until_start(), 1)
        state["approval"] = self._approval_for(i)
        state["challenge"] = self._challenge_for(i)
        state["must_wait"] = self.must_wait(i)
        state["hints"] = self.hints
        state["recent_moves"] = self._moves_since_own(i)
        await send(self.players[i]["ws"], state)

    def _moves_since_own(self, seat: int) -> List[Dict[str, Any]]:
        """The moves that others made after this player's last one, oldest first."""
        moves: List[Dict[str, Any]] = []
        for move in self.move_history:
            if move["action"] == "challenge_accepted":
                del moves[-1:]  # the move before it was taken back
            else:
                moves.append(move)
        own = [i for i, move in enumerate(moves) if move["seat"] == seat]
        return moves[own[-1] + 1 :] if own else moves

    def _approval_for(self, i: int) -> Optional[Dict[str, Any]]:
        """The word that waits for approval, as player *i* sees it."""
        move = self.open_move
        if move is None or not move.awaits:
            return None
        return {
            "player_name": self.players[move.author]["name"],
            "words": [word.upper() for word in move.unknown_words],
            "yours": i in move.awaits,
            "challenged": move.challenger is not None,
        }

    def _challenge_for(self, i: int) -> Optional[Dict[str, Any]]:
        """The challenge that waits for an answer, as player *i* sees it."""
        move = self.open_move
        if move is None or move.challenger is None:
            return None
        return {
            "challenger": self.players[move.challenger]["name"],
            "challenged": self.players[move.author]["name"],
            "yours": i == move.author,
        }

    async def broadcast_game_over(self):
        """Send all players the final board, then the game-over payload."""
        if self.game is None:
            return
        self.cancel_turn_timer()
        await self.broadcast_game_state()
        payload = serialize_game_over(self.game, time_penalties=self.time_penalties())
        await self.broadcast(payload)


class RoomManager:
    """Central registry of active rooms."""

    def __init__(self):
        self.rooms: Dict[str, Room] = {}

    def create_room(self, address: Optional[str] = None) -> Optional[Room]:
        """Create a new room with a unique code, or return None when there is no place for it."""
        rooms = list(self.rooms.values())
        if address is not None:
            of_address = [room for room in rooms if room.address == address]
            if not self._make_place(of_address, limits.ROOMS_PER_ADDRESS):
                return None
        if not self._make_place(list(self.rooms.values()), limits.ROOMS):
            return None
        for _ in range(100):
            code = _generate_room_code()
            if code not in self.rooms:
                room = Room(code, address)
                self.rooms[code] = room
                return room
        raise RuntimeError("Failed to generate unique room code")

    def _make_place(self, rooms: List[Room], limit: int) -> bool:
        """Whether one more fits. If the limit is reached, an empty room has to go.

        It is one of the address that has the most rooms, and there the one that
        is empty for the longest time. So many rooms of one visitor do not push
        out the game of another.
        """
        if len(rooms) < limit:
            return True
        empty = [room for room in rooms if room.empty_since is not None]
        if not empty:
            return False
        count = Counter(room.address for room in rooms)
        first = max(empty, key=lambda room: (count[room.address], -room.empty_since))
        self.remove_room(first.code)
        return True

    def get_room(self, code: str) -> Optional[Room]:
        """Look up a room by its code."""
        return self.rooms.get(code.upper())

    def remove_room(self, code: str):
        """Delete a room from the registry."""
        room = self.rooms.pop(code.upper(), None)
        if room is not None:
            room.cancel_removal()  # or it would later remove another room with this code
