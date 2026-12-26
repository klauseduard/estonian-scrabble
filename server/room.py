"""Room management for multiplayer Scrabble over WebSockets."""

import asyncio
import logging
import random
import secrets
import string
import time
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from fastapi import WebSocket, WebSocketDisconnect

from game.ai_player import Move
from game.state import GameState

from .serialization import serialize_game_over, serialize_game_state

logger = logging.getLogger(__name__)


async def _send(ws: WebSocket, message: Dict[str, Any]):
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


class Room:
    """A single game room holding a WebSocket connection per player.

    During a game, disconnected players have ``ws`` set to ``None`` so their
    slot (and rack) is preserved for reconnection.
    """

    def __init__(self, room_code: str):
        self.code: str = room_code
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
        # have pressed "Mängi uuesti" hold the seats. The viewers still look at
        # the result, and the absent pressed it and then lost the connection.
        self.rematch_open: bool = False
        self.viewers: List[Dict[str, Any]] = []
        self.absent: List[str] = []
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
        self._turn_deadline: Optional[float] = None  # event-loop time
        # Optional chess clock (issue #39): total seconds per player.
        # clock_remaining may go negative — overtime is penalized 10 points
        # per started minute at game end, per tournament rules.
        self.game_time_limit: Optional[int] = None
        self.clock_remaining: List[float] = []
        self._clock_running_for: Optional[int] = None
        self._clock_started_at: Optional[float] = None
        # AI player tracking — indices of players controlled by the AI engine
        self.ai_players: Set[int] = set()
        # Challenge support: snapshot of game state before last commit
        self._pre_commit_snapshot: Optional[GameState] = None
        # Name of the player whose move can be challenged
        self._challengeable_player: Optional[str] = None
        self._challenge_pending: Optional[Dict[str, Any]] = None  # active challenge info
        # Track which players have acknowledged a forced word
        self._force_acks: set = set()  # player indices who clicked OK
        self._force_required_acks: set = set()  # player indices who must acknowledge
        # Words of this game that the word log already holds, and those of the
        # forced move that are not in the dictionary
        self.logged_words: Set[Tuple[str, str]] = set()
        # Words of the computer that the player challenged; it leaves them alone in this game
        self.challenged_words: Set[str] = set()
        self.forced_unknown_words: List[str] = []
        self._removal_task: Optional[Any] = None  # asyncio.Task, set while nobody is connected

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
    def one_human(self) -> bool:
        """Whether a single person plays, against one or more computers."""
        return len(self.players) - len(self.ai_players) == 1

    @property
    def computer_names(self) -> Set[str]:
        return {self.players[i]["name"] for i in self.ai_players}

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
        for i, player in enumerate(self.players):
            if player["ws"] is ws:
                self.players.pop(i)
                self.index_ai_players()
                return i
        return None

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
        self.viewers = [p for p in people if p["ws"] is not None]
        self.absent = []
        self.players = [p for i, p in enumerate(self.players) if i in self.ai_players]
        self.index_ai_players()
        self.cancel_turn_timer()
        self.clear_challenge(force_check=False)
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
        self.forced_unknown_words = []

    def seat_viewer(self, ws: WebSocket) -> int:
        """Give a viewer a seat in the next game. Return the index."""
        viewer = next(v for v in self.viewers if v["ws"] is ws)
        self.viewers.remove(viewer)
        return self.add_player(viewer["name"], ws)

    @property
    def missing_for_rematch(self) -> List[str]:
        """Whom the people in the seats still wait for."""
        return [v["name"] for v in self.viewers] + self.absent

    def is_viewer(self, ws: WebSocket) -> bool:
        """Whether this connection still looks at the result of the last game."""
        return any(v["ws"] is ws for v in self.viewers)

    def remove_viewer(self, ws: WebSocket):
        """Forget a viewer who left."""
        self.viewers = [v for v in self.viewers if v["ws"] is not ws]

    def reconnect_player(self, name: str, ws: WebSocket) -> Optional[int]:
        """Reconnect a disconnected player by name. Return index or None."""
        index = self._free_seat(name)
        if index is not None:
            self.players[index]["ws"] = ws
        return index

    def _free_seat(self, name: str) -> Optional[int]:
        """The seat of a disconnected person: of this very name, or of one in other case."""
        away = {
            p["name"]: i
            for i, p in enumerate(self.players)
            if p["ws"] is None and i not in self.ai_players
        }
        if name in away:
            return away[name]
        return next((i for n, i in away.items() if n.casefold() == name.casefold()), None)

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
        old, player["ws"] = player["ws"], ws
        if old is not None:
            await _send(old, {"type": "seat_moved"})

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

    def schedule_removal(self, seconds: float, remove: Callable[[], None]):
        """Call *remove* after *seconds*, unless somebody returns before that."""
        self.cancel_removal()
        self.empty_since = time.time()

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
    def force_pending(self) -> bool:
        """Whether a forced word still waits for somebody's approval."""
        return not self._force_required_acks <= self._force_acks

    def record_move(self, move: Dict[str, Any]):
        """Set the last move and append it to the game's move history.

        This ends the turn, and with it the hint. The mark stays also when the
        player took the word back and played something else.
        """
        if self.turn_hint:
            move["hint"] = True
        self.turn_hint = None
        self.last_move = move
        self.last_move_at = time.time()
        self.move_history.append(move)

    def turn_time_remaining(self) -> Optional[int]:
        """Seconds left on the current turn's timer, or None if untimed."""
        if self._turn_deadline is None:
            return None
        loop = asyncio.get_event_loop()
        return max(0, int(round(self._turn_deadline - loop.time())))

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
        self._clock_started_at = asyncio.get_event_loop().time()

    def stop_clock(self):
        """Stop the running clock and deduct the elapsed time."""
        if self._clock_running_for is None:
            return
        elapsed = asyncio.get_event_loop().time() - self._clock_started_at
        self.clock_remaining[self._clock_running_for] -= elapsed
        self._clock_running_for = None
        self._clock_started_at = None

    def clock_snapshot(self) -> Optional[Dict[str, Any]]:
        """Live per-player clock state for the game_state payload."""
        if not self.game_time_limit or not self.clock_remaining:
            return None
        remaining = list(self.clock_remaining)
        if self._clock_running_for is not None:
            elapsed = asyncio.get_event_loop().time() - self._clock_started_at
            remaining[self._clock_running_for] -= elapsed
        return {
            "remaining": [int(round(r)) for r in remaining],
            "running_for": self._clock_running_for,
        }

    def time_penalties(self) -> Optional[List[int]]:
        """Overtime penalties at game end: 10 points per started minute."""
        if not self.game_time_limit or not self.clock_remaining:
            return None
        self.stop_clock()
        return [
            int(-(-max(0.0, -r) // 60)) * 10  # ceil(overtime / 60) * 10
            for r in self.clock_remaining
        ]

    async def broadcast(self, message: Dict[str, Any], exclude: Optional[WebSocket] = None):
        """Send a JSON message to all connected players, optionally excluding one."""
        for player in self.players:
            ws = player["ws"]
            if ws is not None and ws is not exclude:
                await _send(ws, message)

    def save_snapshot(self, player_name: str):
        """Save a lightweight snapshot of mutable game state before a commit.

        Only copies the data that changes during a commit (board, racks,
        scores, tile bag, etc.) — NOT the heavy WordList/Hunspell dictionary.
        """
        game = self.game
        if game is None:
            return
        self._pre_commit_snapshot = {
            "board": [row[:] for row in game.board],
            "players": [
                {
                    "name": p.name,
                    "score": p.score,
                    "rack": p.rack[:],
                    "card_points": p.card_points,
                }
                for p in game.players
            ],
            "tile_bag": game.tile_bag[:],
            "supply": game.supply[:],
            "form_card": dict(game.form_card),
            "current_pairs": game.current_pairs[:],
            "laid_pairs": game.laid_pairs[:],
            "current_player_idx": game.current_player_idx,
            "current_turn_tiles": set(game.current_turn_tiles),
            "blank_designations": dict(game.blank_designations),
            "consecutive_passes": game.consecutive_passes,
            "game_over": game.game_over,
            "first_move": game.first_move,
            "end_game_applied": getattr(game, "_end_game_applied", False),
            "end_game_details": [dict(d) for d in getattr(game, "end_game_details", [])],
        }
        self._challengeable_player = player_name
        self._challenge_pending = None

    def restore_snapshot(self) -> bool:
        """Restore game state from the saved snapshot. Returns True on success."""
        snap = self._pre_commit_snapshot
        if snap is None or self.game is None:
            return False
        game = self.game
        game.board = [row[:] for row in snap["board"]]
        for i, pdata in enumerate(snap["players"]):
            game.players[i].name = pdata["name"]
            game.players[i].score = pdata["score"]
            game.players[i].rack = pdata["rack"][:]
            game.players[i].card_points = pdata["card_points"]
        game.tile_bag = snap["tile_bag"][:]
        game.supply = snap["supply"][:]
        game.form_card = dict(snap["form_card"])
        game.current_pairs = snap["current_pairs"][:]
        game.laid_pairs = snap["laid_pairs"][:]
        game.current_player_idx = snap["current_player_idx"]
        game.current_turn_tiles = set(snap["current_turn_tiles"])
        game.blank_designations = dict(snap["blank_designations"])
        game.consecutive_passes = snap["consecutive_passes"]
        game.game_over = snap["game_over"]
        game.first_move = snap["first_move"]
        # Undo any end-game adjustment applied by the retracted move —
        # otherwise the guard flag stays set and the real game end would
        # silently skip the tile adjustment (issue #36).
        game._end_game_applied = snap["end_game_applied"]
        game.end_game_details = [dict(d) for d in snap["end_game_details"]]
        # Clear deferred draw — move is being undone, no tiles should be drawn
        game._deferred_draw_count = 0
        game._deferred_draw_player_idx = None
        # Re-validate so word_validator state is consistent
        game.validate_current_placement()
        self._pre_commit_snapshot = None
        self._challengeable_player = None
        self._challenge_pending = None
        self._force_acks.clear()
        self._force_required_acks.clear()
        return True

    def clear_challenge(self, force_check: bool = True):
        """Clear challenge state and draw any deferred tiles.

        Called when the next player acts (place/pass/exchange), signalling
        that the previous move is accepted and the challenge window is closed.

        For forced words, the challenge window stays open until all other
        players have acknowledged. Set force_check=False to skip this guard.
        """
        if force_check and self._force_required_acks:
            # Forced word still waiting for acknowledgement — don't clear yet
            return
        if self.game is not None and self.game.has_deferred_draw:
            self.game.draw_deferred_tiles()
        self._pre_commit_snapshot = None
        self._challengeable_player = None
        self._challenge_pending = None
        self._force_acks.clear()
        self._force_required_acks.clear()

    def set_force_ack_required(self, committer_name: str):
        """Mark that all human players except the committer must acknowledge a forced word.

        Tracked by player index, not name — names are not guaranteed
        unique across the room's lifetime (issue #36).
        """
        self._force_acks.clear()
        self._force_required_acks = {
            i
            for i, p in enumerate(self.players)
            if p["name"] != committer_name and i not in self.ai_players
        }

    def add_force_ack(self, player_index: int) -> bool:
        """Record a required player's acknowledgement.

        Acks from players outside the required set are ignored.
        Returns True once every required player has acknowledged.
        """
        if player_index in self._force_required_acks:
            self._force_acks.add(player_index)
        return self._force_required_acks.issubset(self._force_acks)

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
            last_move = {**last_move, "challengeable": self._challengeable_player is not None}
        state = serialize_game_state(self.game, i, last_move=last_move)
        state["your_player_index"] = i
        state["move_history"] = self.move_history
        state["ai_players"] = sorted(self.ai_players)
        state["turn_time_limit"] = self.turn_time_limit
        state["turn_time_remaining"] = self.turn_time_remaining()
        state["game_clock"] = self.clock_snapshot()
        state["approval"] = self._approval_for(i)
        state["hints"] = self.hints
        state["recent_moves"] = self._moves_since_own(self.players[i]["name"])
        await _send(self.players[i]["ws"], state)

    def _moves_since_own(self, name: str) -> List[Dict[str, Any]]:
        """The moves that others made after this player's last one, oldest first."""
        moves: List[Dict[str, Any]] = []
        for move in self.move_history:
            if move["action"] == "challenge_accepted":
                del moves[-1:]  # the move before it was taken back
            else:
                moves.append(move)
        own = [i for i, move in enumerate(moves) if move["player_name"] == name]
        return moves[own[-1] + 1 :] if own else moves

    def _approval_for(self, i: int) -> Optional[Dict[str, Any]]:
        """The forced word that waits for approval, as player *i* sees it.

        The last move is that word: nobody can move until it is settled.
        """
        if not self.force_pending or self.last_move is None:
            return None
        return {
            "player_name": self.last_move["player_name"],
            "words": [word.upper() for word in self.forced_unknown_words],
            "yours": i in self._force_required_acks - self._force_acks,
            "challenged": self._challenge_pending is not None,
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

    def create_room(self) -> Room:
        """Create a new room with a unique code."""
        for _ in range(100):
            code = _generate_room_code()
            if code not in self.rooms:
                room = Room(code)
                self.rooms[code] = room
                return room
        raise RuntimeError("Failed to generate unique room code")

    def get_room(self, code: str) -> Optional[Room]:
        """Look up a room by its code."""
        return self.rooms.get(code.upper())

    def remove_room(self, code: str):
        """Delete a room from the registry."""
        self.rooms.pop(code.upper(), None)
