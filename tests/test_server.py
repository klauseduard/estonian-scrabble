"""Tests for the FastAPI WebSocket server."""

import ast
import asyncio
import datetime
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import ANY, AsyncMock, MagicMock, patch

from fastapi import WebSocket, WebSocketDisconnect

from game.ai_player import Move
from game.forms import FormIndexUnavailableError
from game.state import GameState
from server import app as app_module
from server.open_move import OpenMove
from server.results import Results
from server.room import (
    SECONDS_PER_POINT,
    Room,
    RoomManager,
    _generate_room_code,
    lay_seconds,
)
from server.serialization import serialize_game_over, serialize_game_state
from server.word_log import WordLog

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def setUpModule():
    """The server shares one word list; the tests must not load the real one."""
    from server.app import _shared_wordlist

    _shared_wordlist.cache_clear()
    patcher = patch("server.app.make_wordlist", side_effect=MockWordList)
    patcher.start()
    unittest.addModuleCleanup(patcher.stop)
    unittest.addModuleCleanup(_shared_wordlist.cache_clear)
    # Nor the index of forms, which only some machines have
    forms = patch("server.app._shared_form_index", side_effect=FormIndexUnavailableError("test"))
    forms.start()
    unittest.addModuleCleanup(forms.stop)


class MockWordList:
    """A mock wordlist that treats configured words as valid."""

    def __init__(self):
        self.words: set = set()

    def is_valid_word(self, word: str) -> bool:
        return word.lower() in self.words


def _create_game(num_players: int = 2, valid_words=None) -> GameState:
    """Create a GameState with a mock wordlist and empty racks."""
    with patch("game.state.make_wordlist") as MockWL:
        mock_wl = MockWordList()
        if valid_words:
            mock_wl.words = {w.lower() for w in valid_words}
        MockWL.return_value = mock_wl
        game = GameState(num_players=num_players)
    for player in game.players:
        game.tile_bag.extend(player.rack)
        player.rack.clear()
    return game


def _make_ws() -> AsyncMock:
    """Return a mock WebSocket with send_json."""
    ws = AsyncMock()
    ws.send_json = AsyncMock()
    return ws


# ---------------------------------------------------------------------------
# Room / RoomManager tests
# ---------------------------------------------------------------------------


class TestRoomCode(unittest.TestCase):
    """Room code generation."""

    def test_code_length_and_format(self):
        code = _generate_room_code()
        self.assertEqual(len(code), 4)
        self.assertTrue(code.isalpha())
        self.assertTrue(code.isupper())


class TestRoomManager(unittest.TestCase):
    """Room creation and lookup."""

    def test_create_and_get_room(self):
        mgr = RoomManager()
        room = mgr.create_room()
        self.assertIsInstance(room, Room)
        self.assertIs(mgr.get_room(room.code), room)

    def test_get_nonexistent_room(self):
        mgr = RoomManager()
        self.assertIsNone(mgr.get_room("ZZZZ"))

    def test_remove_room(self):
        mgr = RoomManager()
        room = mgr.create_room()
        code = room.code
        mgr.remove_room(code)
        self.assertIsNone(mgr.get_room(code))


class TestRoom(unittest.TestCase):
    """Room player management."""

    def test_add_and_count_players(self):
        room = Room("TEST")
        ws1 = _make_ws()
        ws2 = _make_ws()
        idx0 = room.add_player("Alice", ws1)
        idx1 = room.add_player("Bob", ws2)
        self.assertEqual(idx0, 0)
        self.assertEqual(idx1, 1)
        self.assertEqual(room.player_count, 2)

    def test_remove_player(self):
        room = Room("TEST")
        ws = _make_ws()
        room.add_player("Alice", ws)
        removed = room.remove_player(ws)
        self.assertEqual(removed, 0)
        self.assertEqual(room.player_count, 0)

    def test_remove_unknown_ws(self):
        room = Room("TEST")
        ws = _make_ws()
        self.assertIsNone(room.remove_player(ws))

    def test_get_player_index(self):
        room = Room("TEST")
        ws1, ws2 = _make_ws(), _make_ws()
        room.add_player("Alice", ws1)
        room.add_player("Bob", ws2)
        self.assertEqual(room.get_player_index(ws1), 0)
        self.assertEqual(room.get_player_index(ws2), 1)
        self.assertIsNone(room.get_player_index(_make_ws()))


# ---------------------------------------------------------------------------
# Serialization tests
# ---------------------------------------------------------------------------


class TestSerialization(unittest.TestCase):
    """GameState serialization with hidden-information enforcement."""

    def test_rack_only_visible_to_owner(self):
        """Player 0's rack must appear in their payload, not player 1's."""
        game = _create_game(num_players=2)
        game.players[0].rack = ["a", "b", "c"]
        game.players[1].rack = ["x", "y", "z"]

        state_p0 = serialize_game_state(game, player_index=0)
        state_p1 = serialize_game_state(game, player_index=1)

        self.assertEqual(state_p0["rack"], ["a", "b", "c"])
        self.assertEqual(state_p1["rack"], ["x", "y", "z"])
        # Ensure racks are not cross-leaked
        self.assertNotIn("x", state_p0["rack"])
        self.assertNotIn("a", state_p1["rack"])

    def test_board_serialized_fully(self):
        game = _create_game()
        game.board[7][7] = "e"
        state = serialize_game_state(game, player_index=0)
        self.assertEqual(state["board"][7][7], "e")
        self.assertIsNone(state["board"][0][0])

    def test_tiles_remaining_is_count(self):
        game = _create_game()
        state = serialize_game_state(game, player_index=0)
        self.assertEqual(state["tiles_remaining"], len(game.tile_bag))

    def test_current_turn_tiles_only_for_active_player(self):
        """Only the active player should receive current_turn_tiles."""
        game = _create_game()
        game.players[0].rack = ["a"]
        game.place_tile(7, 7, 0)

        state_p0 = serialize_game_state(game, player_index=0)
        state_p1 = serialize_game_state(game, player_index=1)

        self.assertEqual(len(state_p0["current_turn_tiles"]), 1)
        self.assertEqual(state_p1["current_turn_tiles"], [])

    def test_game_over_payload(self):
        game = _create_game()
        game.players[0].score = 50
        game.players[1].score = 30
        payload = serialize_game_over(game)
        self.assertEqual(payload["type"], "game_over")
        self.assertEqual(len(payload["scores"]), 2)
        self.assertEqual(payload["scores"][0]["final_score"], 50)
        self.assertEqual(payload["scores"][0]["word_score"], 50)


# ---------------------------------------------------------------------------
# WebSocket integration tests (async)
# ---------------------------------------------------------------------------


class TestWebSocketFlow(unittest.TestCase):
    """End-to-end game flow via the WebSocket handler functions."""

    def setUp(self):
        """Import handler functions and reset the global room manager."""
        from server.app import (
            _handle_commit_turn,
            _handle_create_room,
            _handle_exchange_tiles,
            _handle_join_room,
            _handle_pass_turn,
            _handle_place_tile,
            _handle_start_game,
            room_manager,
        )

        self.create_room = _handle_create_room
        self.join_room = _handle_join_room
        self.start_game = _handle_start_game
        self.place_tile = _handle_place_tile
        self.commit_turn = _handle_commit_turn
        self.pass_turn = _handle_pass_turn
        self.exchange_tiles = _handle_exchange_tiles
        self.room_manager = room_manager
        # Clear any leftover rooms
        self.room_manager.rooms.clear()

    def _run(self, coro):
        """Run an async coroutine synchronously."""
        return asyncio.get_event_loop().run_until_complete(coro)

    def test_create_and_join_room(self):
        ws1 = _make_ws()
        ws2 = _make_ws()

        room = self._run(self.create_room(ws1, {"player_name": "Alice"}))
        self.assertIsNotNone(room)
        # Check room_created response
        ws1.send_json.assert_called_once()
        msg = ws1.send_json.call_args[0][0]
        self.assertEqual(msg["type"], "room_created")
        self.assertEqual(msg["player_index"], 0)

        room2 = self._run(self.join_room(ws2, {"room_code": room.code, "player_name": "Bob"}))
        self.assertIs(room2, room)
        self.assertEqual(room.player_count, 2)

    def test_join_nonexistent_room_returns_error(self):
        ws = _make_ws()
        result = self._run(self.join_room(ws, {"room_code": "ZZZZ", "player_name": "Bob"}))
        self.assertIsNone(result)
        msg = ws.send_json.call_args[0][0]
        self.assertEqual(msg["type"], "error")

    @patch("server.app.random.shuffle")
    @patch("server.app.GameState")
    def test_start_game_creates_game_state(self, MockGS, _mock_shuffle):
        """Starting a game with 2 players should create a GameState."""
        mock_game = MagicMock()
        mock_game.game_over = False
        mock_game.current_player_idx = 0
        mock_game.board = [[None] * 15 for _ in range(15)]
        mock_game.tile_bag = ["a"] * 80
        mock_game.current_turn_tiles = set()
        mock_game.current_pairs = []
        mock_game.players = [
            MagicMock(name="Alice", score=0, rack=["a", "b"]),
            MagicMock(name="Bob", score=0, rack=["c", "d"]),
        ]
        mock_game.calculate_turn_score.return_value = []
        MockGS.return_value = mock_game

        ws1, ws2 = _make_ws(), _make_ws()
        room = self._run(self.create_room(ws1, {"player_name": "Alice"}))
        self._run(self.join_room(ws2, {"room_code": room.code, "player_name": "Bob"}))
        self._run(self.start_game(ws1, room))

        self.assertTrue(room.started)
        MockGS.assert_called_once_with(num_players=2, wordlist=ANY, form_index=None, domino=False)

    def test_start_game_requires_two_players(self):
        ws = _make_ws()
        room = self._run(self.create_room(ws, {"player_name": "Alice"}))
        ws.send_json.reset_mock()

        self._run(self.start_game(ws, room))
        msg = ws.send_json.call_args[0][0]
        self.assertEqual(msg["type"], "error")
        self.assertFalse(room.started)

    def test_pass_turn_flow(self):
        """Passing turn should advance to next player."""
        ws1, ws2 = _make_ws(), _make_ws()
        room = self._run(self.create_room(ws1, {"player_name": "Alice"}))
        self._run(self.join_room(ws2, {"room_code": room.code, "player_name": "Bob"}))

        with patch("server.app.GameState") as MockGS, patch("server.app.random.shuffle"):
            mock_game = MagicMock()
            mock_game.game_over = False
            mock_game.current_player_idx = 0
            mock_game.board = [[None] * 15 for _ in range(15)]
            mock_game.tile_bag = ["a"] * 80
            mock_game.current_turn_tiles = set()
            mock_game.current_pairs = []
            mock_game.players = [
                MagicMock(name="Alice", score=0, rack=["a"]),
                MagicMock(name="Bob", score=0, rack=["b"]),
            ]
            mock_game.calculate_turn_score.return_value = []
            MockGS.return_value = mock_game
            self._run(self.start_game(ws1, room))

        # Pass turn as player 0
        self._run(self.pass_turn(ws1, room))
        room.game.next_player.assert_called_once()

    def test_wrong_player_gets_error(self):
        """A non-active player attempting an action should receive an error."""
        ws1, ws2 = _make_ws(), _make_ws()
        room = self._run(self.create_room(ws1, {"player_name": "Alice"}))
        self._run(self.join_room(ws2, {"room_code": room.code, "player_name": "Bob"}))

        with patch("server.app.GameState") as MockGS, patch("server.app.random.shuffle"):
            mock_game = MagicMock()
            mock_game.game_over = False
            mock_game.current_player_idx = 0
            mock_game.board = [[None] * 15 for _ in range(15)]
            mock_game.tile_bag = ["a"] * 80
            mock_game.current_turn_tiles = set()
            mock_game.current_pairs = []
            mock_game.players = [
                MagicMock(name="Alice", score=0, rack=["a"]),
                MagicMock(name="Bob", score=0, rack=["b"]),
            ]
            mock_game.calculate_turn_score.return_value = []
            MockGS.return_value = mock_game
            self._run(self.start_game(ws1, room))

        ws2.send_json.reset_mock()
        # Player 1 (Bob) tries to pass but it's player 0's turn
        self._run(self.pass_turn(ws2, room))
        msg = ws2.send_json.call_args[0][0]
        self.assertEqual(msg["type"], "error")
        self.assertEqual(msg["message"], app_module._ERR_NOT_YOUR_TURN)


class TestMoveHistory(unittest.TestCase):
    """The room keeps a full move history and sends it with the game state."""

    def _run(self, coro):
        return asyncio.get_event_loop().run_until_complete(coro)

    def test_record_move_sets_last_move_and_appends(self):
        room = Room("ABCD")
        first = {"action": "pass", "player_name": "Alice", "seat": 0}
        second = {"action": "exchange", "player_name": "Bob", "seat": 1, "tile_count": 3}
        room.record_move(first)
        room.record_move(second)
        self.assertIs(room.last_move, second)
        self.assertEqual(room.move_history, [first, second])

    def test_pass_and_exchange_handlers_append_history(self):
        from server.app import (
            _handle_create_room,
            _handle_join_room,
            _handle_pass_turn,
            room_manager,
        )

        room_manager.rooms.clear()
        ws1, ws2 = _make_ws(), _make_ws()
        room = self._run(_handle_create_room(ws1, {"player_name": "Alice"}))
        self._run(_handle_join_room(ws2, {"room_code": room.code, "player_name": "Bob"}))
        room.game = _create_game(2)
        room.game.players[0].name = "Alice"
        room.game.players[1].name = "Bob"
        room.started = True

        self._run(_handle_pass_turn(ws1, room))
        self.assertEqual(len(room.move_history), 1)
        self.assertEqual(room.move_history[0]["action"], "pass")
        self.assertEqual(room.move_history[0]["player_name"], "Alice")

        self._run(_handle_pass_turn(ws2, room))
        self.assertEqual(len(room.move_history), 2)

    def test_broadcast_game_state_includes_move_history(self):
        room = Room("ABCD")
        room.game = _create_game(2)
        ws = _make_ws()
        room.add_player("Alice", ws)
        room.record_move({"action": "pass", "player_name": "Alice", "seat": 0})

        self._run(room.broadcast_game_state())
        payload = ws.send_json.call_args[0][0]
        self.assertEqual(
            payload["move_history"], [{"action": "pass", "player_name": "Alice", "seat": 0}]
        )


class TestForceCommitVsAI(unittest.TestCase):
    """Force-commit is rejected without human opponents (issue #37).

    With only AI opponents the approval set would be empty and any
    garbage word would commit unopposed.
    """

    def _run(self, coro):
        return asyncio.get_event_loop().run_until_complete(coro)

    def _make_room(self, opponent_is_ai):
        from server.app import _handle_create_room, room_manager

        room_manager.rooms.clear()
        ws = _make_ws()
        room = self._run(_handle_create_room(ws, {"player_name": "Klaus"}))
        if opponent_is_ai:
            room.add_ai_player("Arvuti", "medium")
        else:
            room.add_player("Mari", _make_ws())
        room.game = _create_game(2)
        room.game.players[0].name = "Klaus"
        room.game.players[1].name = "Arvuti" if opponent_is_ai else "Mari"
        room.game.players[0].rack = ["z", "s"]
        room.started = True
        return ws, room

    def test_force_commit_rejected_when_only_ai_opponents(self):
        from server.app import _handle_force_commit

        ws, room = self._make_room(opponent_is_ai=True)
        ws.send_json.reset_mock()
        self._run(_handle_force_commit(ws, room))
        msg = ws.send_json.call_args[0][0]
        self.assertEqual(msg["type"], "error")
        self.assertEqual(app_module._ERR_NOBODY_TO_APPROVE, msg["message"])
        self.assertEqual(room.move_history, [])

    def test_force_commit_allowed_with_human_opponent(self):
        from server.app import _handle_force_commit

        ws, room = self._make_room(opponent_is_ai=False)
        ws.send_json.reset_mock()
        # Place a garbage word so the force-commit has something to commit
        room.game.place_tile(7, 7, 0)
        room.game.place_tile(7, 8, 0)
        self._run(_handle_force_commit(ws, room))
        # Not rejected by the AI guard: the move committed
        self.assertEqual(len(room.move_history), 1)
        self.assertEqual(room.move_history[0]["action"], "word")
        self.assertTrue(room.move_history[0]["forced"])


class TestTurnTimer(unittest.TestCase):
    """Optional per-turn time limit (issue #38)."""

    def _run(self, coro):
        return asyncio.get_event_loop().run_until_complete(coro)

    def _make_started_room(self, turn_time_limit=None):
        from server.app import _handle_create_room, _handle_join_room, room_manager

        room_manager.rooms.clear()
        ws1, ws2 = _make_ws(), _make_ws()
        payload = {"player_name": "Alice"}
        if turn_time_limit is not None:
            payload["turn_time_limit"] = turn_time_limit
        room = self._run(_handle_create_room(ws1, payload))
        self._run(_handle_join_room(ws2, {"room_code": room.code, "player_name": "Bob"}))
        room.game = _create_game(2)
        room.game.players[0].name = "Alice"
        room.game.players[1].name = "Bob"
        room.started = True
        return room

    def test_create_room_accepts_allowed_limits(self):
        for limit in (60, 120, 300):
            with self.subTest(limit=limit):
                room = self._make_started_room(turn_time_limit=limit)
                self.assertEqual(room.turn_time_limit, limit)

    def test_create_room_rejects_invalid_limits(self):
        for limit in (45, -1, "60", True, 10_000):
            with self.subTest(limit=limit):
                room = self._make_started_room(turn_time_limit=limit)
                self.assertIsNone(room.turn_time_limit)

    def test_timer_not_armed_when_untimed_or_ai_turn(self):
        from server.app import _arm_turn_timer

        room = self._make_started_room()
        _arm_turn_timer(room)
        self.assertIsNone(room._turn_timer_task)

        room.turn_time_limit = 60
        room.ai_players = {room.game.current_player_idx}
        _arm_turn_timer(room)
        self.assertIsNone(room._turn_timer_task)
        room.cancel_turn_timer()

    def test_timeout_auto_passes_and_records_history(self):
        from server.app import _arm_turn_timer

        room = self._make_started_room()
        room.turn_time_limit = 0.05  # directly set a tiny limit for the test

        async def scenario():
            _arm_turn_timer(room)
            self.assertIsNotNone(room._turn_timer_task)
            self.assertIsNotNone(room.turn_time_remaining())
            # Prevent the handler re-arming for the next player after the
            # timeout fires, so exactly one auto-pass happens.
            room.turn_time_limit = None
            await asyncio.sleep(0.2)

        self._run(scenario())
        self.assertEqual(room.game.current_player_idx, 1)  # turn advanced
        self.assertEqual(len(room.move_history), 1)
        move = room.move_history[0]
        self.assertEqual(move["action"], "pass")
        self.assertTrue(move["timeout"])
        self.assertEqual(move["player_name"], "Alice")

    def test_rearm_cancels_previous_timer(self):
        from server.app import _arm_turn_timer

        room = self._make_started_room()
        room.turn_time_limit = 60

        async def scenario():
            _arm_turn_timer(room)
            first_task = room._turn_timer_task
            _arm_turn_timer(room)
            await asyncio.sleep(0)
            self.assertTrue(first_task.cancelled() or first_task.done())
            room.cancel_turn_timer()

        self._run(scenario())
        self.assertEqual(room.move_history, [])  # no timeout fired


class TestChessClock(unittest.TestCase):
    """Tournament chess clock with overtime penalties (issue #39)."""

    def _run(self, coro):
        return asyncio.get_event_loop().run_until_complete(coro)

    def _make_started_room(self, **create_payload):
        from server.app import _handle_create_room, _handle_join_room, room_manager

        room_manager.rooms.clear()
        ws1, ws2 = _make_ws(), _make_ws()
        room = self._run(_handle_create_room(ws1, {"player_name": "Alice", **create_payload}))
        self._run(_handle_join_room(ws2, {"room_code": room.code, "player_name": "Bob"}))
        room.game = _create_game(2)
        room.game.players[0].name = "Alice"
        room.game.players[1].name = "Bob"
        room.init_game_clock(2)
        room.started = True
        return room

    def test_whoever_joins_learns_how_time_is_counted(self):
        from server.app import _handle_create_room, _handle_join_room, public_lobby, room_manager

        room_manager.rooms.clear()
        host, guest = _make_ws(), _make_ws()
        wish = {"player_name": "Alice", "public": True, "game_time_limit": 600, "hints": False}
        room = self._run(_handle_create_room(host, wish))
        self._run(_handle_join_room(guest, {"room_code": room.code, "player_name": "Bob"}))
        expected = {"turn_time_limit": None, "game_time_limit": 600, "hints": False}
        listed = self._run(public_lobby())["rooms"][0]
        self.assertEqual({key: listed[key] for key in expected}, expected)
        for ws, kind in ((host, "room_created"), (guest, "room_joined")):
            sent = [c.args[0] for c in ws.send_json.call_args_list]
            frame = next(f for f in sent if f["type"] == kind)
            self.assertEqual({key: frame[key] for key in expected}, expected, kind)

    def test_create_room_accepts_allowed_budgets(self):
        for limit in (300, 600, 900, 1500):
            with self.subTest(limit=limit):
                room = self._make_started_room(game_time_limit=limit)
                self.assertEqual(room.game_time_limit, limit)
                self.assertEqual(room.clock_remaining, [float(limit)] * 2)

    def test_create_room_rejects_invalid_budgets(self):
        for limit in (240, 599, "900", True, -600):
            with self.subTest(limit=limit):
                room = self._make_started_room(game_time_limit=limit)
                self.assertIsNone(room.game_time_limit)

    def test_chess_clock_wins_over_turn_timer(self):
        room = self._make_started_room(game_time_limit=900, turn_time_limit=60)
        self.assertEqual(room.game_time_limit, 900)
        self.assertIsNone(room.turn_time_limit)

    def test_clock_deducts_elapsed_time(self):
        room = self._make_started_room(game_time_limit=600)

        async def scenario():
            room.start_clock(0)
            await asyncio.sleep(0.1)
            room.stop_clock()

        self._run(scenario())
        self.assertLess(room.clock_remaining[0], 600.0)
        self.assertEqual(room.clock_remaining[1], 600.0)

    def test_clock_snapshot_reflects_running_player(self):
        room = self._make_started_room(game_time_limit=600)

        async def scenario():
            room.start_clock(1)
            return room.clock_snapshot()

        snap = self._run(scenario())
        room.stop_clock()
        self.assertEqual(snap["running_for"], 1)
        self.assertEqual(len(snap["remaining"]), 2)

    def test_each_started_six_seconds_of_overtime_cost_a_point(self):
        room = self._make_started_room(game_time_limit=600)
        for left, points in ((130, 0), (0, 0), (-1, 1), (-6, 1), (-7, 2), (-60, 10), (-150, 25)):
            with self.subTest(left=left):
                room.clock_remaining = [float(left), 130.0]
                self.assertEqual(room.time_penalties(), [points, 0])

    def test_the_penalty_agrees_with_the_seconds_that_the_page_shows(self):
        room = self._make_started_room(game_time_limit=600)
        room.clock_remaining = [-6.4, -0.3]  # shown as 0:06 and 0:00
        self.assertEqual(room.time_penalties(), [1, 0])

    def test_game_over_payload_applies_penalties(self):
        from server.serialization import serialize_game_over

        game = _create_game(2)
        game.players[0].score = 100
        game.players[1].score = 90
        payload = serialize_game_over(game, time_penalties=[30, 0])
        self.assertEqual(payload["scores"][0]["time_penalty"], -30)
        self.assertEqual(payload["scores"][0]["final_score"], 70)
        self.assertEqual(payload["scores"][1]["time_penalty"], 0)
        self.assertEqual(payload["scores"][1]["final_score"], 90)

    def _arm_after(self, room, tiles):
        """The state of the clocks right after a move with so many tiles."""
        from server.app import _arm_turn_timer

        async def scenario():
            room.record_move({"action": "word", "seat": 1, "tiles": [{}] * tiles})
            _arm_turn_timer(room)
            seen = room.clock_snapshot(), room.turn_time_remaining(), room.seconds_until_start()
            room.cancel_turn_timer()
            return seen

        return self._run(scenario())

    def test_the_time_of_a_player_begins_when_the_last_tile_lies(self):
        room = self._make_started_room(game_time_limit=600)
        clock, _, wait = self._arm_after(room, 5)
        self.assertEqual((clock["running_for"], clock["remaining"][0]), (0, 600))
        self.assertAlmostEqual(wait, lay_seconds(5), delta=0.1)
        room._clock_started_at -= 10
        self.assertAlmostEqual(room.clock_snapshot()["remaining"][0], 600 - 10 + wait, delta=1)
        room.stop_clock()

    def test_whoever_acts_before_that_loses_no_time(self):
        room = self._make_started_room(game_time_limit=600)
        self._arm_after(room, 7)
        room.stop_clock()
        self.assertEqual(room.clock_remaining[0], 600.0)

    def test_the_limit_for_a_turn_waits_for_the_tiles_too(self):
        room = self._make_started_room(turn_time_limit=60)
        _, left, wait = self._arm_after(room, 5)
        self.assertEqual(left, 60)  # and not 62
        self.assertAlmostEqual(wait, lay_seconds(5), delta=0.1)

    def test_a_pass_lays_nothing(self):
        room = self._make_started_room(game_time_limit=600)
        room.record_move({"action": "pass", "seat": 1})
        self.assertEqual(room.seconds_until_start(), 0)

    def test_the_clock_of_a_computer_runs_from_the_start_and_never_ends_its_turn(self):
        room = self._make_started_room(game_time_limit=600)
        room.ai_players = {0}
        clock, _, wait = self._arm_after(room, 5)
        self.assertEqual((clock["running_for"], wait), (0, 0))
        self.assertIsNone(room._turn_timer_task)
        room._clock_started_at -= 10
        room.stop_clock()
        self.assertAlmostEqual(room.clock_remaining[0], 590, delta=1)

    def test_the_page_counts_the_penalty_and_the_limits_as_the_server_does(self):
        scripts = Path(__file__).parent.parent / "web" / "js"
        step = re.search(r"SECONDS_PER_POINT = (\d+);", (scripts / "clock.js").read_text("utf-8"))
        self.assertEqual(int(step.group(1)), SECONDS_PER_POINT)
        offered = re.findall(r"values: \[([\d, ]+)\]", (scripts / "time.js").read_text("utf-8"))
        turn, game = ({int(n) for n in values.split(",")} for values in offered)
        self.assertEqual(turn, app_module._TURN_TIME_LIMITS)
        self.assertEqual(game, app_module._GAME_TIME_LIMITS)

    def test_the_server_waits_as_long_as_the_page_lays_the_tiles(self):
        script = (Path(__file__).parent.parent / "web" / "js" / "laying.js").read_text("utf-8")
        page = {k: int(v) for k, v in re.findall(r"^const ([A-Z_]+) = (\d+);", script, re.M)}
        for tiles in range(1, 10):
            shown = (page["AFTER_SIGNAL"] + page["FALL"] + (tiles - 1) * page["NEXT_TILE"]) / 1000
            with self.subTest(tiles=tiles):
                self.assertGreaterEqual(lay_seconds(tiles), shown)
                self.assertLess(lay_seconds(tiles), shown + 0.5)

    def test_deep_overtime_backstop_auto_passes(self):
        from server.app import _arm_turn_timer

        room = self._make_started_room(game_time_limit=600)
        room.clock_remaining = [-601.0, 600.0]  # Alice past the overtime cap

        async def scenario():
            _arm_turn_timer(room)
            await asyncio.sleep(0.1)

        self._run(scenario())
        room.stop_clock()
        self.assertEqual(room.game.current_player_idx, 1)
        self.assertEqual(len(room.move_history), 1)
        self.assertTrue(room.move_history[0]["timeout"])


class TestAITurnExecution(unittest.TestCase):
    """The AI turn handler places blank tiles with a designated letter."""

    def _run(self, coro):
        return asyncio.get_event_loop().run_until_complete(coro)

    def test_ai_plays_blank_tile_with_designation(self):
        from server.app import _execute_ai_turn, _handle_create_room, room_manager

        room_manager.rooms.clear()
        ws = _make_ws()
        room = self._run(_handle_create_room(ws, {"player_name": "Klaus"}))
        room.add_ai_player("Arvuti (tugev)", "strong")
        room.game = _create_game(2, valid_words=["kass"])
        room.game.wordlist.strict = room.game.wordlist  # mock has no strict variant
        room.game.players[0].name = "Klaus"
        room.game.players[1].name = "Arvuti (tugev)"
        room.game.players[1].rack = ["k", "a", "s", "_"]
        room.game.current_player_idx = 1
        room.game.first_move = True
        room.started = True

        self._run(_execute_ai_turn(room))

        played = "".join(room.game.board[7][c] or "" for c in range(4, 12))
        self.assertIn("kass", played + "".join(room.game.board[r][7] or "" for r in range(4, 12)))
        self.assertEqual(len(room.game.blank_designations), 1)
        move = room.move_history[-1]
        self.assertEqual(move["action"], "word")
        self.assertEqual(move["total_score"], 6)  # blank scores 0, center DW doubles


class TestChallengeStateMachine(unittest.TestCase):
    """Challenge/force-ack state machine fixes (issue #36)."""

    def _run(self, coro):
        return asyncio.get_event_loop().run_until_complete(coro)

    def _make_room(self, names=("Alice", "Bob")):
        from server.app import _handle_create_room, _handle_join_room, room_manager

        room_manager.rooms.clear()
        sockets = [_make_ws() for _ in names]
        room = self._run(_handle_create_room(sockets[0], {"player_name": names[0]}))
        for ws, name in zip(sockets[1:], names[1:]):
            self._run(_handle_join_room(ws, {"room_code": room.code, "player_name": name}))
        room.game = _create_game(len(names))
        for i, name in enumerate(names):
            room.game.players[i].name = name
        room.started = True
        return room, sockets

    def test_challenged_player_disconnect_drops_pending_challenge(self):
        from server.app import _cleanup_connection

        room, sockets = self._make_room()
        room.open_move = OpenMove(0, room.game.snapshot(), challenger=1)

        self._run(_cleanup_connection(room, sockets[0]))  # Alice's socket dies
        self.assertIsNone(room.open_move.challenger)
        # Bob got a challenge_resolved with result "dropped"
        types = [
            call.args[0].get("result")
            for call in sockets[1].send_json.call_args_list
            if call.args[0].get("type") == "challenge_resolved"
        ]
        self.assertIn("dropped", types)

    def test_force_ack_ignored_from_committer_and_counted_once(self):
        from server.app import _handle_force_ack

        room, sockets = self._make_room(("Alice", "Bob", "Carol"))
        room.open_move = OpenMove(0, room.game.snapshot(), unknown_words=["ks"], awaits={1, 2})

        # The committer's own ack must not count
        self._run(_handle_force_ack(sockets[0], room))
        self.assertEqual(room.open_move.awaits, {1, 2})

        # Bob acks twice — counted once, still pending
        self._run(_handle_force_ack(sockets[1], room))
        self._run(_handle_force_ack(sockets[1], room))
        self.assertEqual(room.open_move.awaits, {2})

    def test_duplicate_name_rejected_at_join(self):
        from server.app import _handle_join_room

        room, _ = self._make_room()
        room.started = False  # joining is a pre-game action
        ws = _make_ws()
        result = self._run(_handle_join_room(ws, {"room_code": room.code, "player_name": "Alice"}))
        self.assertIsNone(result)
        msg = ws.send_json.call_args[0][0]
        self.assertEqual(msg["type"], "error")
        self.assertIn("juba kasutusel", msg["message"])

    def test_start_game_requires_host(self):
        from server.app import _handle_start_game

        room, sockets = self._make_room()
        room.started = False
        sockets[1].send_json.reset_mock()
        self._run(_handle_start_game(sockets[1], room))
        msg = sockets[1].send_json.call_args[0][0]
        self.assertEqual(msg["type"], "error")
        self.assertFalse(room.started)


class TestChallengeFlow(unittest.TestCase):
    """The challenge state machine: challenge -> accept | refuse.

    Issue #37 proposes extending challenges to AI moves. These pin the current
    rules first — who may challenge, who may resolve, and what happens to the
    snapshot in each outcome — so that change has something to push against.
    """

    def setUp(self):
        from server.app import (
            _handle_challenge,
            _handle_challenge_accept,
            _handle_challenge_refuse,
            _handle_create_room,
            _handle_join_room,
            room_manager,
        )

        self.challenge = _handle_challenge
        self.accept = _handle_challenge_accept
        self.refuse = _handle_challenge_refuse
        room_manager.rooms.clear()

        self.ws_alice, self.ws_bob = _make_ws(), _make_ws()
        self.room = self._run(_handle_create_room(self.ws_alice, {"player_name": "Alice"}))
        self._run(
            _handle_join_room(self.ws_bob, {"room_code": self.room.code, "player_name": "Bob"})
        )
        self.game = _create_game(2)
        self.game.players[0].name = "Alice"
        self.game.players[1].name = "Bob"
        self.room.game = self.game
        self.room.started = True

        # Alice has just committed a move, so it is challengeable.
        self.room.open_move = OpenMove(0, self.game.snapshot())
        self.ws_alice.send_json.reset_mock()
        self.ws_bob.send_json.reset_mock()

    def _run(self, coro):
        return asyncio.get_event_loop().run_until_complete(coro)

    def _frames(self, ws, frame_type):
        return [
            call.args[0]
            for call in ws.send_json.call_args_list
            if call.args[0].get("type") == frame_type
        ]

    def _assert_error(self, ws):
        self.assertTrue(self._frames(ws, "error"), "expected an error frame")

    # -- raising a challenge ------------------------------------------------

    def test_bob_can_challenge_alices_move(self):
        self._run(self.challenge(self.ws_bob, self.room))
        self.assertEqual(self.room.open_move.challenger, 1)
        announced = self._frames(self.ws_alice, "challenge")
        self.assertEqual(len(announced), 1)
        self.assertEqual(announced[0]["challenger"], "Bob")

    def test_alice_cannot_challenge_her_own_move(self):
        self._run(self.challenge(self.ws_alice, self.room))
        self._assert_error(self.ws_alice)
        self.assertIsNone(self.room.open_move.challenger)

    def test_challenge_needs_something_to_challenge(self):
        self.room.open_move = None
        self._run(self.challenge(self.ws_bob, self.room))
        self._assert_error(self.ws_bob)

    def test_challenge_rejected_once_game_is_over(self):
        self.game.game_over = True
        self._run(self.challenge(self.ws_bob, self.room))
        self._assert_error(self.ws_bob)
        self.assertIsNone(self.room.open_move.challenger)

    def test_second_challenge_while_one_is_pending_is_rejected(self):
        self._run(self.challenge(self.ws_bob, self.room))
        self.ws_bob.send_json.reset_mock()
        self._run(self.challenge(self.ws_bob, self.room))
        self._assert_error(self.ws_bob)

    # -- accepting ----------------------------------------------------------

    def test_accepting_restores_the_snapshot_and_clears_the_challenge(self):
        self._run(self.challenge(self.ws_bob, self.room))
        self.ws_bob.send_json.reset_mock()

        self._run(self.accept(self.ws_alice, self.room))

        self.assertIsNone(self.room.open_move)
        resolved = self._frames(self.ws_bob, "challenge_resolved")
        self.assertEqual(len(resolved), 1)
        self.assertEqual(resolved[0]["result"], "accepted")

    def test_only_the_challenged_player_may_accept(self):
        self._run(self.challenge(self.ws_bob, self.room))
        self.ws_bob.send_json.reset_mock()

        # Bob raised the challenge; he cannot also accept it on Alice's behalf.
        self._run(self.accept(self.ws_bob, self.room))

        self._assert_error(self.ws_bob)
        self.assertIsNotNone(self.room.open_move.challenger)

    def test_accepting_without_a_pending_challenge_is_rejected(self):
        self._run(self.accept(self.ws_alice, self.room))
        self._assert_error(self.ws_alice)

    # -- refusing -----------------------------------------------------------

    def test_refusing_clears_the_challenge_but_keeps_the_snapshot(self):
        """Deliberate: a refusal leaves the move challengeable by someone else."""
        self._run(self.challenge(self.ws_bob, self.room))
        self.ws_bob.send_json.reset_mock()

        self._run(self.refuse(self.ws_alice, self.room))

        self.assertIsNone(self.room.open_move.challenger)
        self.assertEqual(self.room.open_move.author, 0)
        resolved = self._frames(self.ws_bob, "challenge_resolved")
        self.assertEqual(resolved[0]["result"], "refused")

    def test_only_the_challenged_player_may_refuse(self):
        self._run(self.challenge(self.ws_bob, self.room))
        self.ws_bob.send_json.reset_mock()
        self._run(self.refuse(self.ws_bob, self.room))
        self._assert_error(self.ws_bob)
        self.assertIsNotNone(self.room.open_move.challenger)

    def test_refusing_without_a_pending_challenge_is_rejected(self):
        self._run(self.refuse(self.ws_alice, self.room))
        self._assert_error(self.ws_alice)

    # -- unknown sockets ----------------------------------------------------

    def test_stranger_cannot_accept_or_refuse(self):
        self._run(self.challenge(self.ws_bob, self.room))
        for handler in (self.accept, self.refuse):
            with self.subTest(handler=handler.__name__):
                stranger = _make_ws()
                self._run(handler(stranger, self.room))
                self._assert_error(stranger)
                self.assertIsNotNone(self.room.open_move.challenger)


class TestInputValidation(unittest.TestCase):
    """Malformed WebSocket payloads must produce error frames, never exceptions.

    An uncaught exception used to escape the receive loop and skip disconnect
    cleanup, leaving a stale player slot and a wedged room (GitHub issue #34).
    """

    def setUp(self):
        from server.app import (
            _dispatch,
            _handle_challenge,
            _handle_chat,
            _handle_create_room,
            _handle_designate_blank,
            _handle_exchange_tiles,
            _handle_join_room,
            _handle_move_tile,
            _handle_place_tile,
            _handle_remove_tile,
            room_manager,
        )

        self.dispatch = _dispatch
        self.chat = _handle_chat
        self.challenge = _handle_challenge
        self.designate_blank = _handle_designate_blank
        self.exchange_tiles = _handle_exchange_tiles
        self.place_tile = _handle_place_tile
        self.remove_tile = _handle_remove_tile
        self.move_tile = _handle_move_tile
        room_manager.rooms.clear()

        # A started 2-player room with a real (mock-wordlist) game
        self.ws1, self.ws2 = _make_ws(), _make_ws()
        self.room = self._run(_handle_create_room(self.ws1, {"player_name": "Alice"}))
        self._run(_handle_join_room(self.ws2, {"room_code": self.room.code, "player_name": "Bob"}))
        self.game = _create_game(2)
        self.game.players[0].name = "Alice"
        self.game.players[1].name = "Bob"
        self.game.players[0].rack = ["a", "b", "c", "d", "e", "f", "_"]
        self.room.game = self.game
        self.room.started = True
        self.ws1.send_json.reset_mock()

    def _run(self, coro):
        return asyncio.get_event_loop().run_until_complete(coro)

    def _assert_error(self, ws):
        msg = ws.send_json.call_args[0][0]
        self.assertEqual(msg["type"], "error")

    def test_place_tile_rejects_malformed_payloads(self):
        payloads = [
            {"row": "x", "col": 7, "tile_idx": 0},
            {"row": 999, "col": 7, "tile_idx": 0},
            {"row": [1], "col": 7, "tile_idx": 0},
            {"row": 7, "col": -1, "tile_idx": 0},
            {"row": 7, "col": 7, "tile_idx": "0"},
            {"row": 7, "col": 7, "tile_idx": 99},
            {"row": 7, "col": 7, "tile_idx": True},
            {"row": 7, "col": 7},
            {"row": 7, "col": 7, "tile_idx": 0, "designated_letter": "qq"},
            {"row": 7, "col": 7, "tile_idx": 0, "designated_letter": 5},
        ]
        for payload in payloads:
            with self.subTest(payload=payload):
                self.ws1.send_json.reset_mock()
                self._run(self.place_tile(self.ws1, self.room, payload))
                self._assert_error(self.ws1)
                self.assertEqual(self.game.current_turn_tiles, set())

    def test_place_tile_still_works_with_valid_payload(self):
        self._run(self.place_tile(self.ws1, self.room, {"row": 7, "col": 7, "tile_idx": 0}))
        self.assertIn((7, 7), self.game.current_turn_tiles)

    def test_move_tile_takes_the_tile_to_the_other_square(self):
        self._run(self.place_tile(self.ws1, self.room, {"row": 7, "col": 7, "tile_idx": 0}))
        letter = self.game.board[7][7]
        rack = list(self.game.current_player.rack)
        move = {"row": 7, "col": 7, "to_row": 8, "to_col": 9}
        self._run(self.move_tile(self.ws1, self.room, move))
        self.assertEqual(self.game.current_turn_tiles, {(8, 9)})
        self.assertEqual((self.game.board[7][7], self.game.board[8][9]), (None, letter))
        self.assertEqual(self.game.current_player.rack, rack)

    def test_move_tile_is_refused_without_a_tile_or_a_free_square(self):
        self._run(self.place_tile(self.ws1, self.room, {"row": 7, "col": 7, "tile_idx": 0}))
        self._run(self.place_tile(self.ws1, self.room, {"row": 7, "col": 8, "tile_idx": 0}))
        self.game.board[7][6] = "x"  # of an earlier move
        good = {"row": 7, "col": 7, "to_row": 7, "to_col": 9}
        for change in ({"row": 3}, {"to_col": 6}, {"to_col": 99}, {"to_row": None}, {"col": [7]}):
            with self.subTest(change=change):
                self.ws1.send_json.reset_mock()
                self._run(self.move_tile(self.ws1, self.room, {**good, **change}))
                self._assert_error(self.ws1)
                self.assertEqual(self.game.current_turn_tiles, {(7, 7), (7, 8)})

    def test_two_tiles_of_this_turn_change_places(self):
        blank = self.game.current_player.rack.index("_")
        place = {"row": 7, "col": 7, "tile_idx": blank, "designated_letter": "õ"}
        self._run(self.place_tile(self.ws1, self.room, place))
        self._run(self.place_tile(self.ws1, self.room, {"row": 7, "col": 8, "tile_idx": 0}))
        rack = list(self.game.current_player.rack)
        move = {"row": 7, "col": 7, "to_row": 7, "to_col": 8}
        self._run(self.move_tile(self.ws1, self.room, move))
        self.assertEqual((self.game.board[7][7], self.game.board[7][8]), ("a", "õ"))
        self.assertEqual(self.game.blank_designations, {(7, 8): "õ"})
        self.assertEqual(self.game.current_turn_tiles, {(7, 7), (7, 8)})
        self.assertEqual(self.game.current_player.rack, rack)

    def test_a_moved_blank_keeps_its_letter(self):
        blank = self.game.current_player.rack.index("_")
        place = {"row": 7, "col": 7, "tile_idx": blank, "designated_letter": "õ"}
        self._run(self.place_tile(self.ws1, self.room, place))
        move = {"row": 7, "col": 7, "to_row": 7, "to_col": 9}
        self._run(self.move_tile(self.ws1, self.room, move))
        self.assertEqual(self.game.blank_designations, {(7, 9): "õ"})
        self.assertEqual(self.game.board[7][9], "õ")

    def test_remove_tile_rejects_malformed_payloads(self):
        for payload in [{"row": [1], "col": 7}, {"row": 7}, {"row": 7, "col": 99}]:
            with self.subTest(payload=payload):
                self.ws1.send_json.reset_mock()
                self._run(self.remove_tile(self.ws1, self.room, payload))
                self._assert_error(self.ws1)

    def test_exchange_tiles_rejects_malformed_payloads(self):
        payloads = [
            {"tile_indices": 5},
            {"tile_indices": ["a"]},
            {"tile_indices": [True]},
            {"tile_indices": list(range(50))},
            {},
        ]
        for payload in payloads:
            with self.subTest(payload=payload):
                self.ws1.send_json.reset_mock()
                self._run(self.exchange_tiles(self.ws1, self.room, payload))
                self._assert_error(self.ws1)

    def test_designate_blank_rejects_invalid_letter(self):
        # Place the blank first (rack index 6)
        self._run(
            self.place_tile(
                self.ws1, self.room, {"row": 7, "col": 7, "tile_idx": 6, "designated_letter": "a"}
            )
        )
        for payload in [
            {"row": 7, "col": 7, "letter": "qwerty"},
            {"row": 7, "col": 7, "letter": 5},
            {"row": 7, "col": 7},
            {"row": "x", "col": 7, "letter": "a"},
        ]:
            with self.subTest(payload=payload):
                self.ws1.send_json.reset_mock()
                self._run(self.designate_blank(self.ws1, self.room, payload))
                self._assert_error(self.ws1)
        # Board still holds the original designation
        self.assertEqual(self.game.board[7][7], "a")

    def test_chat_ignores_non_string_text(self):
        for payload in [{"text": 123}, {"text": ["hi"]}, {}]:
            with self.subTest(payload=payload):
                self.ws1.send_json.reset_mock()
                self.ws2.send_json.reset_mock()
                self._run(self.chat(self.ws1, self.room, payload))
                self.ws2.send_json.assert_not_called()

    def test_challenge_from_unknown_socket_gets_error(self):
        self.room.open_move = OpenMove(0, self.game.snapshot())
        stranger = _make_ws()
        self._run(self.challenge(stranger, self.room))
        self._assert_error(stranger)

    def test_dispatch_rejects_non_dict_action_and_unknown_action(self):
        ws = _make_ws()
        room = self._run(self.dispatch(ws, self.room, {"action": "no_such_action"}))
        self.assertIs(room, self.room)
        self._assert_error(ws)

    def test_create_room_rejects_non_string_name(self):
        ws = _make_ws()
        result = self._run(self.dispatch(ws, None, {"action": "create_room", "player_name": 42}))
        self.assertIsNone(result)
        self._assert_error(ws)

    def test_join_failure_keeps_existing_room_binding(self):
        """A failed join must not detach the socket from its current room."""
        result = self._run(
            self.dispatch(self.ws1, self.room, {"action": "join_room", "room_code": "ZZZZ"})
        )
        self.assertIs(result, self.room)


class _RoomScenario(unittest.TestCase):
    """A started game with real handlers, mock sockets and optional computer players."""

    def _run(self, coro):
        return asyncio.get_event_loop().run_until_complete(coro)

    def _frames(self, ws, frame_type):
        return [
            call.args[0]
            for call in ws.send_json.call_args_list
            if call.args[0].get("type") == frame_type
        ]

    def _last_state(self, ws):
        return self._frames(ws, "game_state")[-1]

    def _waiting(self, *names):
        room, ws = self._start(*names)
        room.started = False
        room.game = None
        return room, ws

    def _start(self, *names, **create_payload):
        """Seat the names in this order; a name that starts with "AI" is a computer player."""
        from server.app import _handle_create_room, _handle_join_room, room_manager

        room_manager.rooms.clear()
        humans = [n for n in names if not n.startswith("AI")]
        sockets = {n: _make_ws() for n in humans}
        room = self._run(
            _handle_create_room(sockets[humans[0]], {"player_name": humans[0], **create_payload})
        )
        for name in humans[1:]:
            self._run(
                _handle_join_room(sockets[name], {"room_code": room.code, "player_name": name})
            )
        by_name = {p["name"]: p for p in room.players}
        room.players = [
            by_name.get(n, {"name": n, "ws": None, "difficulty": "easy"}) for n in names
        ]
        room.ai_players = {i for i, n in enumerate(names) if n.startswith("AI")}
        self.addCleanup(room.cancel_turn_timer)
        if len(names) > 1:
            room.game = _create_game(len(names))
            for i, name in enumerate(names):
                room.game.players[i].name = name
            room.init_game_clock(len(names))
            room.started = True
        return room, sockets

    def _leave(self, room, ws, on_purpose=False):
        from server.app import _cleanup_connection

        self._run(_cleanup_connection(room, ws, on_purpose))

    def _join(self, room, name):
        from server.app import _handle_join_room

        ws = _make_ws()
        joined = self._run(_handle_join_room(ws, {"room_code": room.code, "player_name": name}))
        return ws, joined

    def _place(self, room, letters):
        """Put {(row, col): letter} on the board as the current player's tiles."""
        room.game.current_player.rack = list(letters.values())
        for row, col in letters:
            room.game.place_tile(row, col, 0)
        room.game.validate_current_placement()

    def _commit(self, room, ws, force=False):
        from server.app import _handle_commit_turn, _handle_force_commit

        self._run((_handle_force_commit if force else _handle_commit_turn)(ws, room))

    def _force(self, room, ws):
        """The current player asks for approval of a word that is not in the list."""
        from server.app import _handle_force_commit

        room.game.current_player.rack = ["k", "s"]
        room.game.place_tile(7, 7, 0)
        room.game.place_tile(7, 8, 0)
        self._run(_handle_force_commit(ws, room))


class TestApprovalNeverLocks(_RoomScenario):
    """Whoever must approve a word can always see that, and the game goes on after."""

    def test_state_tells_the_approver_what_waits(self):
        room, ws = self._start("Alice", "Bob")
        self._force(room, ws["Alice"])
        self.assertEqual(
            self._last_state(ws["Bob"])["approval"],
            {"player_name": "Alice", "words": ["KS"], "yours": True, "challenged": False},
        )
        self.assertFalse(self._last_state(ws["Alice"])["approval"]["yours"])

    def test_state_holds_no_approval_otherwise(self):
        room, ws = self._start("Alice", "Bob")
        self._run(room.broadcast_game_state())
        self.assertIsNone(self._last_state(ws["Bob"])["approval"])

    @patch("server.app._execute_ai_turn", new_callable=MagicMock)
    @patch("server.app.asyncio.ensure_future")
    def test_computer_waits_for_the_approval(self, _ensure_future, execute):
        from server.app import _handle_force_ack

        room, ws = self._start("Alice", "AI", "Bob")
        self._force(room, ws["Alice"])
        execute.assert_not_called()

        self._run(_handle_force_ack(ws["Bob"], room))
        execute.assert_called_once()

    def test_approval_still_waits_after_a_refused_challenge(self):
        from server.app import _handle_challenge, _handle_challenge_refuse

        room, ws = self._start("Alice", "Bob")
        self._force(room, ws["Alice"])
        self._run(_handle_challenge(ws["Bob"], room))
        self._run(_handle_challenge_refuse(ws["Alice"], room))
        approval = self._last_state(ws["Bob"])["approval"]
        self.assertTrue(approval["yours"])
        self.assertFalse(approval["challenged"])

    def _approve_during_a_challenge(self):
        """Bob challenges, and Cid approves the word meanwhile."""
        from server.app import _handle_challenge, _handle_force_ack

        room, ws = self._start("Alice", "AI", "Bob", "Cid")
        self._force(room, ws["Alice"])
        with patch("server.app._answer_timeout", MagicMock()):
            self._run(_handle_challenge(ws["Bob"], room))
        self._run(_handle_force_ack(ws["Cid"], room))
        return room, ws

    def _last_approval(self, room, ws):
        from server.app import _handle_force_ack

        self.assertTrue(self._last_state(ws)["approval"]["yours"])
        self._run(_handle_force_ack(ws, room))

    @patch("server.app._execute_ai_turn", new_callable=MagicMock)
    @patch("server.app.asyncio.ensure_future")
    def test_approval_after_a_refusal_resumes_the_game(self, _ensure_future, execute):
        from server.app import _handle_challenge_refuse

        room, ws = self._approve_during_a_challenge()
        self._run(_handle_challenge_refuse(ws["Alice"], room))
        execute.assert_not_called()
        self._last_approval(room, ws["Bob"])
        execute.assert_called_once()
        self.assertIsNone(self._last_state(ws["Bob"])["approval"])

    @patch("server.app._execute_ai_turn", new_callable=MagicMock)
    @patch("server.app.asyncio.ensure_future")
    def test_approval_after_the_challenged_player_left_resumes_the_game(
        self, _ensure_future, execute
    ):
        room, ws = self._approve_during_a_challenge()
        self._leave(room, ws["Alice"])
        self._last_approval(room, ws["Bob"])
        execute.assert_called_once()

    def test_returning_approver_sees_the_question_again(self):
        room, ws = self._start("Alice", "Bob")
        self._force(room, ws["Alice"])
        self._leave(room, ws["Bob"])
        back, _ = self._join(room, "Bob")
        self.assertTrue(self._last_state(back)["approval"]["yours"])


class TestRoomSurvivesDisconnect(_RoomScenario):
    """A reload or a lost connection must not cost the player the game."""

    def test_only_human_returns_to_a_game_against_the_computer(self):
        room, ws = self._start("Alice", "AI")
        room.game.players[0].score = 42
        self._leave(room, ws["Alice"])
        back, joined = self._join(room, "Alice")
        self.assertIs(joined, room)
        self.assertEqual(self._last_state(back)["players"][0]["score"], 42)

    def test_empty_room_is_removed_after_the_grace_period(self):
        from server.app import room_manager

        room, ws = self._start("Alice", "AI")
        with patch("server.app._EMPTY_GAME_SECONDS", 0.02):
            self._leave(room, ws["Alice"])
            self.assertIs(room_manager.get_room(room.code), room)
            self._run(asyncio.sleep(0.05))
        self.assertIsNone(room_manager.get_room(room.code))

    def test_return_cancels_the_removal(self):
        from server.app import room_manager

        room, ws = self._start("Alice", "AI")
        with patch("server.app._EMPTY_GAME_SECONDS", 0.02):
            self._leave(room, ws["Alice"])
            self._join(room, "Alice")
            self._run(asyncio.sleep(0.05))
        self.assertIs(room_manager.get_room(room.code), room)

    def test_a_finished_game_waits_a_little_for_a_lost_connection(self):
        room, ws = self._start("Alice", "AI")
        room.game.game_over = True
        with patch.object(room, "schedule_removal") as schedule:
            self._leave(room, ws["Alice"])
        self.assertEqual(schedule.call_args.args[0], app_module._EMPTY_WAITING_SECONDS)
        self.assertIs(app_module.room_manager.get_room(room.code), room)

    def test_a_finished_game_that_everybody_left_is_removed_at_once(self):
        room, ws = self._start("Alice", "Bob")
        room.game.game_over = True
        for socket in ws.values():
            self.assertIsNotNone(app_module.room_manager.get_room(room.code))
            self._run(app_module._cleanup_connection(room, socket, on_purpose=True))
        self.assertIsNone(app_module.room_manager.get_room(room.code))

    def test_a_page_with_a_result_comes_back_only_to_its_own_seat(self):
        room, ws = self._start("Alice", "Bob")
        token = next(p["token"] for p in room.players if p["name"] == "Bob")
        room.game.game_over = True

        def ask(code):
            page = _make_ws()
            data = {"room_code": code, "player_name": "Bob", "seat_token": token, "only_seat": True}
            self._run(app_module._handle_join_room(page, data))
            return page

        self._leave(room, ws["Bob"])
        self.assertEqual(len(self._frames(ask(room.code), "game_over")), 1)
        # Alice wants another game while the connection of Bob is lost again
        self._leave(room, room.players[1]["ws"])
        self._run(app_module._handle_play_again(ws["Alice"], room))
        for code in (room.code, "ZZZZ"):  # the answer does not tell which room exists
            self.assertEqual(self._frames(ask(code), "error")[0]["code"], "seat_gone")
        self.assertEqual([p["name"] for p in room.players], ["Alice"])

    def test_time_stands_still_while_nobody_is_connected(self):
        for limits in ({"turn_time_limit": 60}, {"game_time_limit": 600}):
            with self.subTest(**limits):
                room, ws = self._start("Alice", "AI", **limits)
                self._run(self._arm(room))
                self.assertIsNotNone(room._turn_timer_task)
                self._leave(room, ws["Alice"])
                self._run(self._arm(room))  # as after the computer's move
                self.assertIsNone(room._turn_timer_task)
                self.assertIsNone(room._clock_running_for)
                self._join(room, "Alice")
                self.assertIsNotNone(room._turn_timer_task)

    @staticmethod
    async def _arm(room):
        from server.app import _arm_turn_timer

        _arm_turn_timer(room)

    def test_return_to_a_finished_game_shows_the_result(self):
        room, ws = self._start("Alice", "Bob")
        self._leave(room, ws["Bob"])
        room.game.game_over = True
        back, _ = self._join(room, "Bob")
        self.assertEqual(len(self._frames(back, "game_over")), 1)

    def test_error_codes_tell_a_lost_room_from_a_seat_still_taken(self):
        room, _ws = self._start("Alice", "AI")
        ws, _ = self._join(room, "Alice")  # the server has not noticed the drop yet
        self.assertEqual(self._frames(ws, "error")[0]["code"], "game_started")
        room.code = "ZZZZ"
        ws, _ = self._join(room, "Alice")
        self.assertEqual(self._frames(ws, "error")[0]["code"], "room_not_found")


class TestWaitingRoomSurvivesDisconnect(_RoomScenario):
    """The host often leaves the page to send the code to a friend."""

    def test_host_returns_as_the_host(self):
        room, ws = self._waiting("Alice", "AI")
        self._leave(room, ws["Alice"])
        back, joined = self._join(room, "Alice")
        self.assertIs(joined, room)
        frame = self._frames(back, "room_joined")[0]
        self.assertEqual((frame["player_index"], frame["is_host"]), (0, True))
        self.assertEqual(frame["players"], ["Alice", "AI"])
        self.assertEqual(frame["ai_players"], ["AI"])

    def test_friend_can_join_while_the_host_is_away(self):
        room, ws = self._waiting("Alice")
        self._leave(room, ws["Alice"])
        friend, joined = self._join(room, "Bob")
        self.assertIs(joined, room)
        frame = self._frames(friend, "room_joined")[0]
        self.assertEqual((frame["player_index"], frame["is_host"]), (1, False))

    def test_fifth_player_learns_that_the_room_is_full(self):
        room, _ws = self._waiting("Alice", "Bob", "Cid", "Dora")
        friend, joined = self._join(room, "Eva")
        self.assertIsNone(joined)
        frame = self._frames(friend, "error")[0]
        self.assertEqual(frame["code"], "room_full")
        self.assertIn("täis", frame["message"])

    def test_friend_who_leaves_gives_up_the_seat(self):
        room, ws = self._waiting("Alice", "Bob", "AI")
        self._leave(room, ws["Bob"])
        frame = self._frames(ws["Alice"], "player_left")[0]
        self.assertEqual(frame["players"], ["Alice", "AI"])
        self.assertEqual(room.ai_players, {1})

    def test_abandoned_waiting_room_is_removed(self):
        from server.app import room_manager

        room, ws = self._waiting("Alice", "AI")
        with patch("server.app._EMPTY_WAITING_SECONDS", 0.02):
            self._leave(room, ws["Alice"])
            self._run(asyncio.sleep(0.05))
        self.assertIsNone(room_manager.get_room(room.code))

    def test_public_list_hides_a_room_whose_host_is_away(self):
        from server.app import public_lobby

        room, ws = self._waiting("Alice")
        room.public = True
        self.assertEqual(len(self._run(public_lobby())["rooms"]), 1)
        self._leave(room, ws["Alice"])
        self.assertEqual(self._run(public_lobby())["rooms"], [])

    def test_public_list_works_while_nobody_sits_in_a_room(self):
        """The only one who wanted another game has gone, and the other looks at the result."""
        room, ws = self._start("Alice", "Bob", public=True)
        room.game.game_over = True
        self._run(app_module._handle_play_again(ws["Alice"], room))
        self._leave(room, ws["Alice"], on_purpose=True)
        self.assertEqual(room.players, [])
        self.assertEqual(self._run(app_module.public_lobby())["rooms"], [])

    def test_a_reload_does_not_give_the_time_of_the_turn_again(self):
        room, ws = self._start("Alice", "AI", turn_time_limit=60)
        self._run(self._arm(room))
        room._turn_deadline -= 40
        token = room.players[0]["token"]
        self._leave(room, ws["Alice"])
        data = {"room_code": room.code, "player_name": "Alice", "seat_token": token}
        back = _make_ws()
        self._run(app_module._handle_join_room(back, data))
        self.assertAlmostEqual(self._last_state(back)["turn_time_remaining"], 20, delta=1)

    async def _arm(self, room):
        app_module._arm_turn_timer(room)


class TestHostWhoIsGone(_RoomScenario):
    """Only the host can start the game, so the others must not wait for a host who left."""

    def setUp(self):
        self.now = 1000.0
        patcher = patch("server.app._now", lambda: self.now)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _press_leave(self, room, ws):
        self._run(app_module._dispatch(ws, room, {"action": "leave_room"}))

    def _wait(self, seconds):
        """Let the time pass, and with it the timer of the room."""
        self.now += seconds
        self._run(asyncio.sleep(0.03))

    def _names(self, room):
        return [player["name"] for player in room.players]

    def test_the_next_person_can_start_when_the_host_leaves(self):
        room, ws = self._waiting("Alice", "Bob", "Cid", "AI")
        self._press_leave(room, ws["Alice"])
        self.assertEqual(self._names(room), ["Bob", "Cid", "AI"])
        for name, index in (("Bob", 0), ("Cid", 1)):
            frame = self._frames(ws[name], "player_left")[0]
            self.assertEqual(frame["player_name"], "Alice")
            self.assertEqual((frame["player_index"], frame["is_host"]), (index, index == 0))
        self._run(app_module._dispatch(ws["Bob"], room, {"action": "start_game"}))
        self.assertTrue(room.started)

    def test_each_learns_the_own_new_seat_when_a_guest_leaves(self):
        room, ws = self._waiting("Alice", "Bob", "Cid")
        self._press_leave(room, ws["Bob"])
        self.assertEqual(self._frames(ws["Alice"], "player_left")[0]["player_index"], 0)
        self.assertTrue(self._frames(ws["Alice"], "player_left")[0]["is_host"])
        self.assertEqual(self._frames(ws["Cid"], "player_left")[0]["player_index"], 1)

    def test_a_host_without_guests_keeps_the_room(self):
        room, ws = self._waiting("Alice", "AI")
        self._press_leave(room, ws["Alice"])
        self.addCleanup(room.cancel_removal)
        self.assertEqual(self._names(room), ["Alice", "AI"])

    @patch("server.app._HOST_AWAY_SECONDS", 0.01)
    def test_a_lost_host_is_replaced_after_a_while(self):
        room, ws = self._waiting("Alice", "Bob")
        self._leave(room, ws["Alice"])
        self.assertEqual(self._names(room), ["Alice", "Bob"], "the phone may show another app")
        self._wait(1)
        self.assertEqual(self._names(room), ["Bob"])
        self.assertTrue(self._frames(ws["Bob"], "player_left")[0]["is_host"])

    @patch("server.app._HOST_AWAY_SECONDS", 0.01)
    def test_a_host_who_returned_keeps_the_seat(self):
        room, ws = self._waiting("Alice", "Bob")
        self._leave(room, ws["Alice"])
        back, _joined = self._join(room, "Alice")
        self._wait(1)
        self.assertEqual(self._names(room), ["Alice", "Bob"])
        self.assertTrue(self._frames(back, "room_joined")[0]["is_host"])

    def test_a_second_loss_starts_the_wait_anew(self):
        room, ws = self._waiting("Alice", "Bob")
        with patch("server.app._HOST_AWAY_SECONDS", 0.01):
            self._leave(room, ws["Alice"])
        self.now += 170
        back, _joined = self._join(room, "Alice")
        self._leave(room, back)
        self._wait(20)  # the first timer ends now, 20 seconds after the second loss
        self.assertEqual(self._names(room), ["Alice", "Bob"])

    def test_a_guest_who_comes_later_does_not_wait_for_a_lost_host(self):
        room, ws = self._waiting("Alice")
        self._leave(room, ws["Alice"])
        self.now += app_module._HOST_AWAY_SECONDS + 5
        friend, _joined = self._join(room, "Bob")
        self.assertEqual(self._names(room), ["Bob"])
        self.assertTrue(self._frames(friend, "player_left")[0]["is_host"])

    @patch("server.app._HOST_AWAY_SECONDS", 0.01)
    def test_a_game_that_has_begun_keeps_the_seat(self):
        room, ws = self._waiting("Alice", "Bob")
        self._leave(room, ws["Alice"])
        room.started = True
        self._wait(1)
        self.assertEqual(self._names(room), ["Alice", "Bob"])

    def test_whoever_left_finds_the_way_back_as_a_guest(self):
        from server.app import seat_status

        room, ws = self._waiting("Alice", "Bob")
        token = room.players[0]["token"]
        self._press_leave(room, ws["Alice"])
        seat = {"room_code": room.code, "seat_token": token}
        self.assertEqual(
            self._run(seat_status(seat)), {"open": True, "started": False, "others": ["Bob"]}
        )
        back = _make_ws()
        self._run(app_module._handle_join_room(back, {**seat, "player_name": "Alice"}))
        self.assertEqual(self._names(room), ["Bob", "Alice"])
        self.assertFalse(self._frames(back, "room_joined")[0]["is_host"])

    def test_no_way_back_into_a_full_room_or_a_running_game(self):
        from server.app import seat_status

        room, ws = self._waiting("Alice", "Bob")
        seat = {"room_code": room.code, "seat_token": room.players[0]["token"]}
        self._press_leave(room, ws["Alice"])
        room.started = True
        self.assertFalse(self._run(seat_status(seat))["open"])
        room.started = False
        for name in ("Cid", "Dora", "Eva"):
            self._join(room, name)
        self.assertFalse(self._run(seat_status(seat))["open"])


class TestPublicRoom(_RoomScenario):
    """The creator decides whether strangers see the game, also while the room waits."""

    def _set(self, room, ws, public):
        message = {"action": "set_public", "public": public}
        self._run(app_module._dispatch(ws, room, message))

    def test_the_creator_can_show_the_waiting_game_and_hide_it_again(self):
        room, ws = self._waiting("Alice", "Bob")
        for public in (True, False):
            self._set(room, ws["Alice"], public)
            self.assertIs(room.public, public)
            for name in ("Alice", "Bob"):
                self.assertIs(self._frames(ws[name], "visibility")[-1]["public"], public)

    def test_nobody_else_can_and_not_after_the_start(self):
        room, ws = self._waiting("Alice", "Bob")
        self._set(room, ws["Bob"], True)
        self._set(room, ws["Alice"], "yes")
        self.assertFalse(room.public)
        room.started = True
        self._set(room, ws["Alice"], True)
        self.assertFalse(room.public)
        self.assertEqual(self._frames(ws["Alice"], "visibility"), [])

    def test_whoever_enters_the_waiting_room_learns_it(self):
        ws, guest = _make_ws(), _make_ws()
        payload = {"player_name": "Alice", "public": True}
        room = self._run(app_module._handle_create_room(ws, payload))
        self.assertIs(self._frames(ws, "room_created")[0]["public"], True)
        payload = {"player_name": "Bob", "room_code": room.code}
        self._run(app_module._handle_join_room(guest, payload))
        self.assertIs(self._frames(guest, "room_joined")[0]["public"], True)


class TestSeatToken(_RoomScenario):
    """A player comes back with the key of the seat, and does not have to remember anything."""

    def _token(self, ws):
        """The key as the player heard it last, in whatever message it came."""
        frames = [call.args[0] for call in ws.send_json.call_args_list]
        return [frame["seat_token"] for frame in frames if "seat_token" in frame][-1]

    def _return(self, room, token, name="Player"):
        from server.app import _handle_join_room

        ws = _make_ws()
        data = {"room_code": room.code, "player_name": name, "seat_token": token}
        return ws, self._run(_handle_join_room(ws, data))

    def _ask(self, room, token):
        from server.app import seat_status

        return self._run(seat_status({"room_code": room.code, "seat_token": token}))

    def test_every_player_gets_a_key_of_their_own(self):
        _room, ws = self._start("Alice", "Bob")
        self.assertGreater(len(self._token(ws["Alice"])), 15)
        self.assertNotEqual(self._token(ws["Alice"]), self._token(ws["Bob"]))

    def test_key_opens_the_seat_although_the_old_connection_seems_alive(self):
        room, ws = self._start("Alice", "Bob")
        token = self._token(ws["Bob"])
        back, joined = self._return(room, token)
        self.assertIs(joined, room)
        self.assertEqual(room.get_player_index(back), 1)
        self.assertEqual(self._last_state(back)["your_player_index"], 1)
        self.assertEqual(self._token(back), token)
        self.assertEqual(len(self._frames(ws["Bob"], "seat_moved")), 1)

    def test_end_of_the_old_connection_does_not_touch_the_seat(self):
        room, ws = self._start("Alice", "Bob")
        back, _ = self._return(room, self._token(ws["Bob"]))
        self._leave(room, ws["Bob"])
        self.assertEqual(room.get_player_index(back), 1)
        self.assertEqual(self._frames(ws["Alice"], "player_disconnected"), [])

    def test_wrong_key_opens_nothing(self):
        room, ws = self._start("Alice", "Bob")
        for token in ("", "x" * 22, None, 5, ["a"]):
            with self.subTest(token=token):
                back, joined = self._return(room, token, name="Bob")
                self.assertIsNone(joined)
                self.assertEqual(self._frames(back, "error")[0]["code"], "game_started")
        self.assertEqual(room.get_player_index(ws["Bob"]), 1)

    def test_key_opens_the_waiting_room(self):
        room, ws = self._start("Alice")
        back, joined = self._return(room, self._token(ws["Alice"]))
        self.assertIs(joined, room)
        self.assertTrue(self._frames(back, "room_joined")[0]["is_host"])

    def test_name_opens_a_free_seat_in_any_case_of_the_letters(self):
        room, ws = self._start("Alice", "Õnne")
        self._leave(room, ws["Õnne"])
        back, joined = self._join(room, "õnne")
        self.assertIs(joined, room)
        self.assertEqual(room.players[room.get_player_index(back)]["name"], "Õnne")

    def test_running_game_tells_who_is_away(self):
        room, ws = self._start("Alice", "Bob", "Cid", "AI")
        self._leave(room, ws["Bob"])
        stranger, joined = self._join(room, "Dora")
        self.assertIsNone(joined)
        self.assertEqual(self._frames(stranger, "error")[0]["away"], ["Bob"])

    def test_status_of_a_seat_in_a_running_game(self):
        room, ws = self._start("Alice", "Bob", "AI")
        token = self._token(ws["Bob"])
        for away in (False, True):
            with self.subTest(away=away):
                if away:
                    self._leave(room, ws["Bob"])
                status = {"open": True, "started": True, "others": ["Alice", "AI"]}
                self.assertEqual(self._ask(room, token), status)

    def test_no_way_back_to_what_is_over_or_unknown(self):
        room, ws = self._start("Alice", "Bob")
        token = self._token(ws["Bob"])
        closed = {"open": False, "started": False, "others": []}
        self.assertEqual(self._ask(room, "x" * 22), closed)
        self.assertEqual(self._ask(room, None), closed)
        room.game.game_over = True
        self.assertEqual(self._ask(room, token), closed)
        room.code = "ZZZZ"
        self.assertEqual(self._ask(room, token), closed)

    def test_waiting_room_is_offered_only_when_the_seat_is_free(self):
        room, ws = self._start("Alice")
        token = self._token(ws["Alice"])
        self.assertFalse(self._ask(room, token)["open"])
        self._leave(room, ws["Alice"])
        self.assertEqual(self._ask(room, token), {"open": True, "started": False, "others": []})


class TestStats(_RoomScenario):
    def test_counts_connected_humans_only(self):
        from server.app import server_stats

        room, ws = self._start("Alice", "AI", "Bob")
        self.assertEqual(self._run(server_stats())["players_connected"], 2)
        room.disconnect_player(ws["Bob"])
        self.assertEqual(self._run(server_stats())["players_connected"], 1)

    def test_a_finished_game_is_not_counted_as_playing(self):
        room, _ws = self._start("Alice", "Bob")
        room.game.game_over = True
        stats = self._run(app_module.server_stats())
        self.assertEqual((stats["rooms_total"], stats["rooms_playing"]), (1, 0))
        self.assertEqual(stats["rooms"][0]["status"], "over")


class TestAdmin(_RoomScenario):
    """The page for the person who runs the server."""

    def _describe(self, room, now):
        from server.admin import describe_room

        return describe_room(room, now)

    def test_game_tells_its_players_its_age_and_its_last_move(self):
        room, _ws = self._start("Alice", "Bob", "AI")
        room.started_at = 1000.0
        with patch("server.room.time.time", return_value=1300.0):
            room.record_move({"action": "pass", "player_name": "Alice", "seat": 0})
        told = self._describe(room, 1360.0)
        self.assertEqual(told["state"], "playing")
        self.assertEqual((told["age"], told["moves"], told["last_move"]), (360, 1, 60))
        self.assertEqual(
            told["players"],
            [
                {"name": "Alice", "here": True, "computer": False},
                {"name": "Bob", "here": True, "computer": False},
                {"name": "AI", "here": True, "computer": True},
            ],
        )

    def test_player_who_is_away_is_marked(self):
        room, ws = self._start("Alice", "Bob")
        self._leave(room, ws["Bob"])
        told = self._describe(room, room.created_at)
        self.assertEqual([p["here"] for p in told["players"]], [True, False])
        self.assertEqual(told["state"], "playing")
        self.assertIsNone(told["left"])

    def test_game_that_everybody_left_is_not_called_playing(self):
        room, ws = self._start("Alice", "AI")
        with patch("server.room.time.time", return_value=2000.0):
            self._leave(room, ws["Alice"])
        told = self._describe(room, 2090.0)
        self.assertEqual((told["state"], told["left"]), ("left", 90))
        self._join(room, "Alice")
        self.assertEqual(self._describe(room, 2100.0)["state"], "playing")

    def test_finished_game_is_not_called_playing(self):
        room, ws = self._start("Alice", "Bob")
        room.game.game_over = True
        self.assertEqual(self._describe(room, room.created_at)["state"], "over")
        for socket in ws.values():
            self._leave(room, socket)
        self.assertEqual(self._describe(room, room.created_at)["state"], "over")

    def test_waiting_room_counts_from_its_creation(self):
        room, _ws = self._start("Alice")
        told = self._describe(room, room.created_at + 30)
        self.assertEqual((told["state"], told["age"]), ("waiting", 30))
        self.assertIsNone(told["last_move"])

    def test_start_of_a_game_starts_its_time(self):
        from server.app import _handle_start_game

        room, ws = self._start("Alice", "Bob")
        room.started, room.game = False, None
        with patch("server.app._shared_wordlist", return_value=MockWordList()):
            with patch("server.app.time.time", return_value=5000.0):
                self._run(_handle_start_game(ws["Alice"], room))
        self.assertEqual(room.started_at, 5000.0)

    def test_next_game_in_the_room_begins_without_a_last_move(self):
        room, _ws = self._start("Alice", "Bob")
        room.record_move({"action": "pass", "player_name": "Alice", "seat": 0})
        room.open_rematch()
        self.assertIsNone(room.last_move_at)
        self.assertEqual(self._describe(room, room.created_at)["state"], "waiting")

    def test_no_address_and_no_key_leave_the_server(self):
        room, ws = self._start("Alice", "Bob")
        ws["Alice"].client = ("10.1.2.3", 5555)
        told = str(self._describe(room, room.created_at))
        self.assertNotIn("10.1.2.3", told)
        self.assertNotIn(room.players[0]["token"], told)
        self.assertNotIn(room.code, told)

    def test_page_opens_only_with_the_password(self):
        from fastapi import HTTPException
        from fastapi.security import HTTPBasicCredentials

        from server.admin import PASSWORD_ENV, check_password

        def status(given, password="küünal"):
            credentials = given and HTTPBasicCredentials(username="", password=given)
            with patch.dict("os.environ", {PASSWORD_ENV: password}):
                try:
                    check_password(credentials)
                except HTTPException as e:
                    return e.status_code
            return 200

        self.assertEqual(status("küünal"), 200)
        with self.assertLogs("server.admin", "WARNING") as log:
            self.assertEqual(status("vale"), 401)
        self.assertNotIn("vale", log.output[0].removeprefix("WARNING:server.admin:"))
        with self.assertNoLogs("server.admin"):  # the browser has not asked for it yet
            self.assertEqual(status(None), 401)
        self.assertEqual(status(None, password=""), 404, "without a password there is no page")

    def test_every_admin_route_asks_for_the_password(self):
        from server.admin import check_password, create_router

        router = create_router(RoomManager(), WordLog(None), Results(None), known=bool)
        self.assertEqual(
            {r.path for r in router.routes},
            {
                "/admin",
                "/admin/page.js",
                "/admin/page.css",
                "/admin/games",
                "/admin/words",
                "/admin/results",
                "/admin/results/{result_id}",
            },
        )
        for route in router.routes:
            self.assertIn(check_password, [d.dependency for d in route.dependencies])

    def test_a_result_with_an_ugly_name_can_be_deleted(self):
        from fastapi import HTTPException

        from server.admin import create_router

        with tempfile.TemporaryDirectory() as tmp:
            results = Results(os.path.join(tmp, "results.jsonl"))
            against = {"people": 0, "easy": 1, "strong": 0}
            result = {"kind": "classic", "players": 2, "score": 300, "against": against}
            results.add(result, "Halb nimi")
            router = create_router(RoomManager(), WordLog(None), results, known=bool)
            listed = next(r for r in router.routes if r.path == "/admin/results").endpoint
            route = next(r for r in router.routes if r.path.endswith("{result_id}"))
            self.assertEqual(route.methods, {"DELETE"})  # no form of another page can send it
            told = self._run(listed())["results"]
            self.assertEqual((told[0]["name"], "day" in told[0]), ("Halb nimi", False))
            self._run(route.endpoint(told[0]["id"]))
            self.assertEqual(self._run(listed())["results"], [])
            with self.assertRaises(HTTPException):
                self._run(route.endpoint(told[0]["id"]))

    def test_page_tells_the_words_that_players_missed(self):
        from server.admin import MAX_WORDS, describe_words

        with tempfile.TemporaryDirectory() as tmp:
            log = WordLog(os.path.join(tmp, "words.tsv"))
            log.add("refused", ["raoke", *(f"sõna{i}" for i in range(MAX_WORDS + 5))])
            log.add("approved", ["sõna7"])
            log.add("challenged", ["graan"])
            told = describe_words(log, known=lambda word: word in ("raoke", "graan"))
        self.assertTrue(told["collecting"])
        self.assertEqual(told["total"], MAX_WORDS + 5)
        self.assertEqual(len(told["wanted"]), MAX_WORDS)
        today = datetime.date.today().isoformat()
        first = {"word": "sõna7", "refused": 1, "approved": 1, "challenged": 0, "last": today}
        self.assertEqual(told["wanted"][0], first)
        self.assertEqual(told["settled"], ["raoke"])
        self.assertEqual([word["word"] for word in told["disputed"]], ["graan"])
        self.assertFalse(describe_words(WordLog(None), known=bool)["collecting"])


class TestEndOfGame(_RoomScenario):
    def test_players_see_the_last_move_before_the_result(self):
        room, ws = self._start("Alice", "Bob")
        room.game.board[7][7] = "a"
        room.game.game_over = True
        self._run(room.broadcast_game_over())
        types = [call.args[0]["type"] for call in ws["Bob"].send_json.call_args_list][-2:]
        self.assertEqual(types, ["game_state", "game_over"])
        self.assertEqual(self._last_state(ws["Bob"])["board"][7][7], "a")

    def test_state_warns_when_a_pass_would_end_the_game(self):
        room, ws = self._start("Alice", "Bob")
        self._run(room.broadcast_game_state())
        self.assertFalse(self._last_state(ws["Alice"])["pass_ends_game"])
        room.game.next_player()
        self._run(room.broadcast_game_state())
        self.assertTrue(self._last_state(ws["Bob"])["pass_ends_game"])

    def test_chat_names_the_exchanged_tiles_in_the_right_case(self):
        from server.app import _handle_exchange_tiles

        for indices, text in (([0], "ühe tähe."), ([0, 1, 2], "3 tähte.")):
            with self.subTest(n=len(indices)):
                room, ws = self._start("Alice", "Bob")
                room.game.players[0].rack = ["a", "e", "s"]
                self._run(_handle_exchange_tiles(ws["Alice"], room, {"tile_indices": indices}))
                chat = self._frames(ws["Bob"], "chat")[-1]["text"]
                self.assertEqual(chat, f"Alice vahetas {text}")

    def test_state_marks_blank_tiles(self):
        room, ws = self._start("Alice", "Bob")
        room.game.players[0].rack = ["_"]
        room.game.place_tile(7, 7, 0, designated_letter="s")
        self._run(room.broadcast_game_state())
        self.assertEqual(self._last_state(ws["Bob"])["blanks"], [{"row": 7, "col": 7}])


class TestRefusedMove(_RoomScenario):
    """ "Kinnita käik" on a move that is not allowed answers with the reason."""

    def test_unknown_word_is_named(self):
        room, ws = self._start("Alice", "AI")
        self._place(room, {(7, 7): "k", (7, 8): "s"})
        self._commit(room, ws["Alice"])
        self.assertEqual(
            self._frames(ws["Alice"], "move_refused"),
            [{"type": "move_refused", "reason": "words", "words": ["KS"]}],
        )
        self.assertEqual(self._frames(ws["Alice"], "error"), [])
        self.assertEqual(len(room.game.current_turn_tiles), 2)

    def test_misplaced_tiles(self):
        room, ws = self._start("Alice", "AI")
        self._place(room, {(7, 7): "k", (9, 9): "s"})
        self._commit(room, ws["Alice"])
        frame = self._frames(ws["Alice"], "move_refused")[0]
        self.assertEqual((frame["reason"], frame["words"]), ("line", []))

    def test_only_the_player_who_moves_sees_the_reason(self):
        room, ws = self._start("Alice", "Bob")
        self._place(room, {(7, 7): "k", (7, 8): "s"})
        self._commit(room, ws["Alice"])
        self.assertEqual(self._frames(ws["Bob"], "move_refused"), [])

    def test_approval_cannot_be_asked_for_misplaced_tiles(self):
        room, ws = self._start("Alice", "Bob")
        self._place(room, {(7, 7): "k", (9, 9): "s"})
        self._commit(room, ws["Alice"], force=True)
        self.assertEqual(self._frames(ws["Alice"], "move_refused")[0]["reason"], "line")
        self.assertFalse(room.game_waits)

    def test_commit_without_tiles_says_nothing_about_words(self):
        room, ws = self._start("Alice", "AI")
        self._commit(room, ws["Alice"])
        self.assertEqual(self._frames(ws["Alice"], "move_refused"), [])
        self.assertEqual(len(self._frames(ws["Alice"], "error")), 1)


class TestWordLogging(_RoomScenario):
    """What the word log learns from a game."""

    def setUp(self):
        patcher = patch("server.app.word_log")
        self.log = patcher.start()
        self.addCleanup(patcher.stop)

    def test_refused_word_is_logged_once_per_game(self):
        room, ws = self._start("Alice", "AI")
        self._place(room, {(7, 7): "k", (7, 8): "s"})
        self._commit(room, ws["Alice"])
        self._commit(room, ws["Alice"])
        self.log.add.assert_called_once_with("refused", ["ks"])

    def test_misplaced_tiles_are_not_logged(self):
        room, ws = self._start("Alice", "AI")
        self._place(room, {(7, 7): "k", (9, 9): "s"})
        self._commit(room, ws["Alice"])
        self.log.add.assert_not_called()

    def test_word_that_everybody_approved_is_logged(self):
        from server.app import _handle_force_ack

        room, ws = self._start("Alice", "Bob")
        self._place(room, {(7, 7): "k", (7, 8): "s"})
        self._commit(room, ws["Alice"], force=True)
        self.log.add.assert_not_called()
        self._run(_handle_force_ack(ws["Bob"], room))
        self.log.add.assert_called_once_with("approved", ["ks"])


class TestRecallTiles(_RoomScenario):
    def test_all_tiles_of_this_turn_return_to_the_rack(self):
        from server.app import _dispatch

        room, ws = self._start("Alice", "Bob")
        room.game.board[7][7] = "a"
        room.game.first_move = False
        room.game.players[0].rack = ["k", "_", "s"]
        room.game.place_tile(8, 7, 0)
        room.game.place_tile(9, 7, 0, designated_letter="e")
        self._run(_dispatch(ws["Alice"], room, {"action": "recall_tiles"}))
        self.assertEqual(sorted(room.game.players[0].rack), ["_", "k", "s"])
        self.assertEqual(room.game.current_turn_tiles, set())
        self.assertEqual(room.game.board[7][7], "a")
        self.assertEqual(self._last_state(ws["Alice"])["current_turn_tiles"], [])

    def test_only_on_your_own_turn(self):
        from server.app import _dispatch

        room, ws = self._start("Alice", "Bob")
        room.game.players[0].rack = ["k"]
        room.game.place_tile(7, 7, 0)
        self._run(_dispatch(ws["Bob"], room, {"action": "recall_tiles"}))
        self.assertEqual(len(room.game.current_turn_tiles), 1)
        self.assertEqual(len(self._frames(ws["Bob"], "error")), 1)


class TestBonusForAllTiles(_RoomScenario):
    def test_bonus_is_separate_from_the_words(self):
        from server.app import _handle_commit_turn

        room, ws = self._start("Alice", "Bob")
        room.game.wordlist.words = {"seitset"}
        room.game.players[0].rack = list("seitset")
        for i in range(7):
            room.game.place_tile(7, 4 + i, 0)
        room.game.validate_current_placement()
        self._run(room.broadcast_game_state())
        self.assertEqual(self._last_state(ws["Alice"])["turn_bonus"], 50)
        self._run(_handle_commit_turn(ws["Alice"], room))
        move = room.last_move
        self.assertEqual(move["words"], [{"word": "SEITSET", "score": 14, "forms": []}])
        self.assertEqual((move["bonus"], move["total_score"]), (50, 64))
        chat = self._frames(ws["Bob"], "chat")[-1]["text"]
        self.assertEqual(chat, "Alice: SEITSET: 14 + 50 lisapunkti = 64 p.")


class TestRecentMoves(_RoomScenario):
    """What happened since the player's own last move."""

    def _word(self, room, name, word):
        return {
            "action": "word",
            "player_name": name,
            "seat": [player.name for player in room.game.players].index(name),
            "words": [{"word": word, "score": 5}],
            "tiles": [{"row": 7, "col": 7}],
        }

    def _recent(self, room, ws):
        self._run(room.broadcast_game_state())
        return [
            m["words"][0]["word"] if m["action"] == "word" else m["action"]
            for m in self._last_state(ws)["recent_moves"]
        ]

    def test_all_moves_since_your_own(self):
        room, ws = self._start("Alice", "AI 1", "AI 2", "Bob")
        for name, word in (("Alice", "A"), ("AI 1", "B"), ("AI 2", "C"), ("Bob", "D")):
            room.record_move(self._word(room, name, word))
        self.assertEqual(self._recent(room, ws["Alice"]), ["B", "C", "D"])
        self.assertEqual(self._recent(room, ws["Bob"]), [])

    def test_everything_before_your_first_move(self):
        room, ws = self._start("Alice", "Bob")
        room.record_move(self._word(room, "Alice", "A"))
        self.assertEqual(self._recent(room, ws["Bob"]), ["A"])

    def test_passes_and_exchanges_count_as_moves(self):
        room, ws = self._start("Alice", "Bob", "Cid")
        room.record_move({"action": "pass", "player_name": "Alice", "seat": 0})
        room.record_move({"action": "exchange", "player_name": "Bob", "seat": 1, "tile_count": 2})
        self.assertEqual(self._recent(room, ws["Cid"]), ["pass", "exchange"])
        self.assertEqual(self._recent(room, ws["Alice"]), ["exchange"])

    def test_move_that_was_taken_back_is_left_out(self):
        room, ws = self._start("Alice", "Bob", "Cid")
        room.record_move(self._word(room, "Alice", "A"))
        room.record_move(self._word(room, "Bob", "B"))
        taken_back = {"action": "challenge_accepted", "challenger": "Cid", "challenged": "Bob"}
        room.record_move(taken_back)
        self.assertEqual(self._recent(room, ws["Cid"]), ["A"])
        self.assertEqual(self._recent(room, ws["Bob"]), ["A"])


class TestRematch(_RoomScenario):
    """ "Mängi uuesti" keeps the same people in the same room."""

    def _finish(self, *names, **create_payload):
        room, ws = self._start(*names, **create_payload)
        room.record_move({"action": "pass", "player_name": names[0], "seat": 0})
        room.game.game_over = True
        for socket in ws.values():
            socket.send_json.reset_mock()
        return room, ws

    def _again(self, room, ws):
        from server.app import _dispatch

        with patch(
            "server.app.GameState", side_effect=lambda num_players, **_: _create_game(num_players)
        ):
            self._run(_dispatch(ws, room, {"action": "play_again"}))

    def _names(self, room):
        return sorted(p["name"] for p in room.players)

    def test_single_human_gets_a_new_game_at_once(self):
        room, ws = self._finish("Alice", "AI")
        old = room.game
        self._again(room, ws["Alice"])
        self.assertTrue(room.started)
        self.assertIsNot(room.game, old)
        self.assertEqual(self._names(room), ["AI", "Alice"])
        self.assertEqual(room.move_history, [])
        self.assertEqual(self._frames(ws["Alice"], "room_joined")[0]["room_code"], room.code)
        self.assertFalse(self._last_state(ws["Alice"])["game_over"])

    def _status(self, ws):
        return self._frames(ws, "rematch")[-1]

    def test_first_of_two_waits_and_both_know_it(self):
        room, ws = self._finish("Alice", "Bob")
        self._again(room, ws["Bob"])
        self.assertFalse(room.started)
        self.assertTrue(self._frames(ws["Bob"], "room_joined")[0]["is_host"])
        for name in ("Alice", "Bob"):
            status = self._status(ws[name])
            self.assertEqual((status["players"], status["waiting_for"]), (["Bob"], ["Alice"]))

    def test_waiting_player_learns_that_nobody_is_left_to_wait_for(self):
        room, ws = self._finish("Alice", "Bob")
        self._again(room, ws["Bob"])
        self._leave(room, ws["Alice"], on_purpose=True)
        self.assertEqual(self._status(ws["Bob"])["waiting_for"], [])

    def _rejoin(self, room, name, **more):
        """The client of a dropped player returns by itself."""
        from server.app import _handle_join_room

        ws = _make_ws()
        with patch(
            "server.app.GameState", side_effect=lambda num_players, **_: _create_game(num_players)
        ):
            token = next(p["token"] for p in room.absent + room.viewers if p["name"] == name)
            data = {"room_code": room.code, "player_name": name, "seat_token": token, **more}
            self._run(_handle_join_room(ws, data))
        return ws

    def _look_again(self, room, name):
        """The page with the result returns by itself, before its player has pressed anything."""
        return self._rejoin(room, name, only_seat=True)

    def _two_ask_and_one_looks(self):
        room, ws = self._finish("Alice", "Bob", "Cid")
        self._again(room, ws["Alice"])
        self._again(room, ws["Bob"])
        return room, ws

    def test_the_game_does_not_start_when_a_viewer_loses_the_connection(self):
        room, ws = self._two_ask_and_one_looks()
        self._leave(room, ws["Cid"])
        self.assertFalse(room.started)
        self.assertEqual(self._status(ws["Alice"])["waiting_for"], ["Cid"])

    def test_a_viewer_who_returns_still_looks_and_then_completes_the_group(self):
        room, ws = self._two_ask_and_one_looks()
        self._leave(room, ws["Cid"])
        back = self._look_again(room, "Cid")
        self.assertFalse(room.started)
        self.assertFalse(self._frames(back, "error"))
        self.assertEqual(self._status(back)["players"], ["Alice", "Bob"])
        self.assertEqual(self._status(ws["Alice"])["waiting_for"], ["Cid"])
        self._again(room, back)
        self.assertTrue(room.started)
        self.assertEqual(self._names(room), ["Alice", "Bob", "Cid"])

    def test_a_viewer_can_press_the_button_without_a_connection(self):
        room, ws = self._two_ask_and_one_looks()
        self._leave(room, ws["Cid"])
        self._rejoin(room, "Cid")
        self.assertTrue(room.started)
        self.assertEqual(self._names(room), ["Alice", "Bob", "Cid"])

    def test_a_viewer_returns_before_the_server_hears_that_the_connection_is_dead(self):
        """A phone changes from Wi-Fi to the mobile network."""
        for looks_first in (True, False):
            with self.subTest(looks_first=looks_first):
                room, ws = self._two_ask_and_one_looks()
                if looks_first:
                    back = self._look_again(room, "Cid")
                    self._leave(room, ws["Cid"])  # now the server hears it
                    self.assertFalse(room.started)
                    self.assertEqual(self._status(ws["Alice"])["waiting_for"], ["Cid"])
                    self._again(room, back)
                else:
                    back = self._rejoin(room, "Cid")
                self.assertFalse(self._frames(back, "error"))
                self.assertTrue(room.started)
                self.assertEqual(self._names(room), ["Alice", "Bob", "Cid"])
                game = room.game
                self._leave(room, ws["Cid"])
                self.assertIs(room.game, game)
                self.assertEqual(room.connected_count, 3)

    def test_the_first_can_start_without_a_viewer_who_does_not_return(self):
        room, ws = self._two_ask_and_one_looks()
        self._leave(room, ws["Cid"])
        token = room.absent[0]["token"]
        self._begin(room, ws["Alice"])
        self.assertEqual(self._names(room), ["Alice", "Bob"])
        back = _make_ws()
        data = {"room_code": room.code, "seat_token": token, "only_seat": True}
        self._run(app_module._handle_join_room(back, data))
        self.assertEqual(self._frames(back, "error")[0]["code"], "seat_gone")

    def test_a_viewer_who_returns_can_still_add_the_result(self):
        room, ws = self._two_ask_and_one_looks()
        next(v for v in room.viewers if v["name"] == "Cid")["result"] = {"players": 3}
        self._leave(room, ws["Cid"])
        with patch.object(app_module.results, "place_of", return_value=2):
            back = self._look_again(room, "Cid")
        self.assertEqual(self._frames(back, "result_offer")[0]["place"], 2)

    def _begin(self, room, ws):
        with patch(
            "server.app.GameState", side_effect=lambda num_players, **_: _create_game(num_players)
        ):
            self._run(app_module._handle_start_game(ws, room))

    def _host_waits_for_a_guest(self):
        """Bob has left. Alice and the new guest Fia are there, and Alice has invited one more."""
        room, ws = self._finish("Alice", "Bob")
        self._again(room, ws["Alice"])
        self._leave(room, ws["Bob"], on_purpose=True)
        ws["Fia"], _ = self._join(room, "Fia")
        self.assertFalse(room.started)
        return room, ws

    def test_who_returns_to_a_room_that_missed_nobody_does_not_start_the_game(self):
        for name in ("Alice", "Fia"):
            with self.subTest(name=name):
                room, ws = self._host_waits_for_a_guest()
                self._leave(room, ws[name])
                self._rejoin(room, name)
                self.assertFalse(room.started)
                self.assertEqual(self._names(room), ["Alice", "Fia"])

    def test_nor_when_all_of_them_return(self):
        room, ws = self._host_waits_for_a_guest()
        self._leave(room, ws["Fia"])
        self._leave(room, ws["Alice"])
        self._rejoin(room, "Alice")
        back = self._rejoin(room, "Fia")
        self.assertFalse(room.started)
        self.assertEqual(self._status(back)["waiting_for"], [])

    def test_nor_when_a_guest_leaves_or_an_old_connection_ends(self):
        room, ws = self._host_waits_for_a_guest()
        ws["Gea"], _ = self._join(room, "Gea")
        self._leave(room, ws["Gea"], on_purpose=True)
        self.assertFalse(room.started)
        self._leave(room, _make_ws())
        self.assertFalse(room.started)

    def test_player_whose_connection_dropped_is_waited_for(self):
        """Alice asks for another game and opens another app to write to Bob."""
        room, ws = self._finish("Alice", "Bob", "AI")
        self._again(room, ws["Alice"])
        self._leave(room, ws["Alice"])
        self._again(room, ws["Bob"])
        self.assertFalse(room.started)
        self.assertEqual(self._status(ws["Bob"])["waiting_for"], ["Alice"])

        back = self._rejoin(room, "Alice")
        self.assertTrue(room.started)
        self.assertEqual(self._names(room), ["AI", "Alice", "Bob"])
        self.assertEqual({room.players[i]["name"] for i in room.ai_players}, {"AI"})
        self.assertFalse(self._last_state(back)["game_over"])

    def test_return_to_the_computers_alone_does_not_start_the_game(self):
        """Bob has left, and Alice opened another app to invite somebody else."""
        room, ws = self._finish("Alice", "Bob", "AI")
        self._again(room, ws["Alice"])
        self._leave(room, ws["Bob"], on_purpose=True)
        self._leave(room, ws["Alice"])
        back = self._rejoin(room, "Alice")
        self.assertFalse(room.started)
        self.assertTrue(self._frames(back, "room_joined")[0]["is_host"])
        self.assertEqual(self._status(back)["waiting_for"], [])

    def test_player_who_leaves_on_purpose_is_not_waited_for(self):
        from server.app import _dispatch

        room, ws = self._finish("Alice", "Bob", "AI")
        self._again(room, ws["Alice"])
        self._run(_dispatch(ws["Alice"], room, {"action": "leave_room"}))
        self._again(room, ws["Bob"])
        self.assertTrue(room.started)
        self.assertEqual(self._names(room), ["AI", "Bob"])

    def test_next_player_learns_to_be_the_host(self):
        room, ws = self._finish("Alice", "Bob", "Cid")
        self._again(room, ws["Alice"])
        self._again(room, ws["Bob"])
        self.assertFalse(self._status(ws["Bob"])["is_host"])
        self._leave(room, ws["Alice"])
        status = self._status(ws["Bob"])
        self.assertEqual((status["is_host"], status["player_index"]), (True, 0))
        self.assertEqual(status["seats"], ["Bob"])

    def test_two_who_want_to_play_need_not_wait_for_one_who_leaves(self):
        room, ws = self._finish("Alice", "Bob", "Cid")
        self._again(room, ws["Alice"])
        self._again(room, ws["Bob"])
        with patch(
            "server.app.GameState", side_effect=lambda num_players, **_: _create_game(num_players)
        ):
            self._leave(room, ws["Cid"], on_purpose=True)
        self.assertTrue(room.started)

    def test_viewer_whom_nobody_waited_for_is_told(self):
        from server.app import _handle_start_game

        room, ws = self._finish("Alice", "Bob", "AI")
        self._again(room, ws["Alice"])
        with patch(
            "server.app.GameState", side_effect=lambda num_players, **_: _create_game(num_players)
        ):
            self._run(_handle_start_game(ws["Alice"], room))
        self.assertEqual(self._status(ws["Bob"])["players"], [])

    def test_game_starts_when_the_last_one_agrees(self):
        room, ws = self._finish("Alice", "Bob", "AI")
        self._again(room, ws["Bob"])
        self.assertFalse(room.started)
        self._again(room, ws["Alice"])
        self.assertTrue(room.started)
        self.assertEqual(self._names(room), ["AI", "Alice", "Bob"])
        self.assertEqual({room.players[i]["name"] for i in room.ai_players}, {"AI"})

    def test_first_can_start_without_the_one_who_does_not_answer(self):
        from server.app import _handle_start_game

        room, ws = self._finish("Alice", "Bob", "AI")
        self._again(room, ws["Alice"])
        with patch(
            "server.app.GameState", side_effect=lambda num_players, **_: _create_game(num_players)
        ):
            self._run(_handle_start_game(ws["Alice"], room))
        self.assertEqual(self._names(room), ["AI", "Alice"])
        self._again(room, ws["Bob"])
        self.assertEqual(self._frames(ws["Bob"], "error")[0]["code"], "game_started")

    def test_player_who_leaves_does_not_start_the_game(self):
        room, ws = self._finish("Alice", "Bob", "AI")
        self._again(room, ws["Alice"])
        self._leave(room, ws["Bob"])
        self.assertFalse(room.started)
        self.assertEqual(self._names(room), ["AI", "Alice"])

    def test_last_one_becomes_the_host_when_the_first_has_gone(self):
        room, ws = self._finish("Alice", "Bob")
        self._again(room, ws["Alice"])
        self._leave(room, ws["Alice"])
        self._again(room, ws["Bob"])
        self.assertFalse(room.started)
        self.assertEqual(self._names(room), ["Bob"])
        self.assertTrue(self._frames(ws["Bob"], "room_joined")[0]["is_host"])

    def test_player_who_was_gone_at_the_end_is_not_waited_for(self):
        room, ws = self._finish("Alice", "Bob", "AI")
        self._leave(room, ws["Bob"])
        self._again(room, ws["Alice"])
        self.assertTrue(room.started)
        self.assertEqual(self._names(room), ["AI", "Alice"])

    def test_waiting_player_sees_the_seats_in_order(self):
        room, ws = self._finish("Alice", "AI", "Bob", "Cid")
        self._again(room, ws["Alice"])
        self._again(room, ws["Bob"])
        frame = self._frames(ws["Alice"], "player_joined")[0]
        self.assertEqual(frame["players"], ["Alice", "Bob", "AI"])

    def test_time_limits_stay(self):
        room, ws = self._finish("Alice", "AI", game_time_limit=600)
        room.clock_remaining = [-5.0, 600.0]
        self._again(room, ws["Alice"])
        self.assertEqual(room.clock_remaining, [600.0, 600.0])

    def test_not_while_a_game_is_running(self):
        room, ws = self._start("Alice", "Bob")
        game = room.game
        self._again(room, ws["Alice"])
        self.assertIs(room.game, game)
        self.assertEqual(self._frames(ws["Alice"], "error")[0]["code"], "game_started")

    def test_empty_room_with_a_waiting_viewer_stays(self):
        from server.app import room_manager

        room, ws = self._finish("Alice", "Bob")
        self._leave(room, ws["Alice"])
        self.assertIs(room_manager.get_room(room.code), room)


class TestSystemMessages(_RoomScenario):
    """The client shows moves in their own list, so the chat must tell them apart."""

    def test_message_that_repeats_a_move_is_marked(self):
        from server.app import _handle_pass_turn

        room, ws = self._start("Alice", "Bob")
        self._run(_handle_pass_turn(ws["Alice"], room))
        frame = self._frames(ws["Bob"], "chat")[-1]
        self.assertEqual((frame["system"], frame["about_move"]), (True, True))

    def test_other_system_message(self):
        from server.app import _handle_challenge

        room, ws = self._start("Alice", "Bob")
        self._force(room, ws["Alice"])
        self._run(_handle_challenge(ws["Bob"], room))
        frame = self._frames(ws["Bob"], "chat")[-1]
        self.assertEqual((frame["system"], frame["about_move"]), (True, False))

    def test_message_from_a_player_is_no_system_message(self):
        from server.app import _handle_chat

        room, ws = self._start("Alice", "Bob")
        self._run(_handle_chat(ws["Alice"], room, {"text": "Tere"}))
        self.assertNotIn("system", self._frames(ws["Bob"], "chat")[-1])

    def test_a_message_bears_the_name_of_its_author(self):
        from server.app import _handle_chat

        room, ws = self._start("Alice", "Bob")
        for name in ws:  # one of them has the turn, the other has not
            self._run(_handle_chat(ws[name], room, {"text": "Tere"}))
            self.assertEqual(self._frames(ws["Bob"], "chat")[-1]["player_name"], name)


class TestChallengeWindow(_RoomScenario):
    def test_first_tile_of_the_next_player_closes_it_for_everybody(self):
        """The third player kept the button, and a tap on it could only fail."""
        room, _ws = self._start("Alice", "Bob", "Cia")
        room.last_move = {"action": "word", "player_name": "Alice", "challengeable": True}
        room.open_move = OpenMove(0, room.game.snapshot())

        def challengeable(name):
            ws = next(p["ws"] for p in room.players if p["name"] == name)
            ws.send_json.reset_mock()
            self._run(room.broadcast_game_state())
            return self._frames(ws, "game_state")[-1]["last_move"]["challengeable"]

        self.assertTrue(challengeable("Cia"))
        room.settle_last_move()  # as when Bob places a tile
        self.assertFalse(challengeable("Cia"))
        self.assertFalse(challengeable("Bob"))


class TestChallengeAComputer(_RoomScenario):
    """A person who plays alone decides about the words of the computer."""

    def _computer_moves(self, *names, words=("kass", "sikk"), rack="kassiku", first_move=True):
        room, sockets = self._start(*names)
        game = room.game
        game.wordlist.words = set(words)
        game.wordlist.strict = game.wordlist  # the mock has no strict variant
        ai = min(room.ai_players)
        game.players[ai].rack = list(rack)
        game.players[names.index("Alice")].rack = list("aeiount")
        game.current_player_idx = ai
        game.first_move = first_move
        self.before = {
            "board": [row[:] for row in game.board],
            "rack": sorted(game.players[ai].rack),
            "bag": sorted(game.tile_bag),
        }
        with patch("server.app.asyncio.sleep", AsyncMock()), self._no_next_turn():
            self._run(app_module._execute_ai_turn(room))
        return room, sockets, ai

    def _no_next_turn(self):
        """The computer's next turn is started by hand, not as a task of its own."""
        return patch("server.app._maybe_run_ai_turn", AsyncMock())

    def _challenge(self, room, ws):
        with self._no_next_turn() as next_turn:
            self._run(app_module._handle_challenge(ws, room))
        return next_turn

    def _played(self, room):
        return [entry["word"].lower() for entry in room.move_history[-1]["words"]]

    def test_the_move_is_taken_back_at_once(self):
        room, sockets, ai = self._computer_moves("Alice", "AI-1")
        self.assertEqual(room.move_history[-1]["action"], "word")
        self.assertTrue(self._last_state(sockets["Alice"])["last_move"]["challengeable"])
        next_turn = self._challenge(room, sockets["Alice"])
        game = room.game
        self.assertEqual(game.board, self.before["board"])
        self.assertEqual(sorted(game.players[ai].rack), self.before["rack"])
        self.assertEqual(sorted(game.tile_bag), self.before["bag"])
        self.assertEqual(game.players[ai].score, 0)
        self.assertEqual(game.current_turn_tiles, set())
        self.assertEqual(game.current_player_idx, ai)
        self.assertTrue(game.first_move)
        self.assertEqual(room.move_history[-1]["action"], "challenge_accepted")
        self.assertIsNone(room.open_move)
        next_turn.assert_awaited_once()

    def test_the_computer_does_not_play_the_word_again(self):
        room, sockets, _ai = self._computer_moves("Alice", "AI-1")
        first = self._played(room)
        self._challenge(room, sockets["Alice"])
        with patch("server.app.asyncio.sleep", AsyncMock()), self._no_next_turn():
            self._run(app_module._execute_ai_turn(room))
        self.assertEqual(room.move_history[-1]["action"], "word")
        self.assertTrue(set(first).isdisjoint(self._played(room)))
        self._challenge(room, sockets["Alice"])
        with patch("server.app.asyncio.sleep", AsyncMock()), self._no_next_turn():
            self._run(app_module._execute_ai_turn(room))
        self.assertEqual(room.move_history[-1]["action"], "pass")

    def test_a_hint_does_not_offer_the_word_either(self):
        room, sockets, _ai = self._computer_moves("Alice", "AI-1", words=("kass",))
        self._challenge(room, sockets["Alice"])
        game = room.game
        game.current_player_idx = 0
        game.players[0].rack = list("kassuuu")
        self._run(app_module._handle_hint(sockets["Alice"], room))
        self.assertTrue(self._frames(sockets["Alice"], "no_hint"))
        self.assertEqual(game.current_turn_tiles, set())

    def test_a_new_game_starts_without_challenged_words(self):
        room, sockets, _ai = self._computer_moves("Alice", "AI-1")
        self._challenge(room, sockets["Alice"])
        self.assertTrue(room.challenged_words)
        room.open_rematch()
        self.assertFalse(room.challenged_words)

    def test_not_among_several_people(self):
        room, sockets, _ai = self._computer_moves("Alice", "Bob", "AI-1")
        self.assertFalse(self._last_state(sockets["Alice"])["last_move"]["challengeable"])
        self._challenge(room, sockets["Alice"])
        error = self._frames(sockets["Alice"], "error")[-1]
        self.assertEqual(error["message"], app_module._ERR_NOT_CHALLENGEABLE)
        self.assertEqual(room.move_history[-1]["action"], "word")

    def test_placing_a_tile_accepts_the_move(self):
        room, sockets, _ai = self._computer_moves("Alice", "AI-1")
        room.settle_last_move()
        self._challenge(room, sockets["Alice"])
        self.assertEqual(room.move_history[-1]["action"], "word")

    def test_the_words_are_logged_as_challenged(self):
        with patch("server.app.word_log") as log:
            room, sockets, _ai = self._computer_moves("Alice", "AI-1")
            words = self._played(room)
            self._challenge(room, sockets["Alice"])
        log.add.assert_called_once_with("challenged", words)

    def test_a_turn_that_was_overtaken_does_nothing(self):
        """Another computer may still think when the move before its own is taken back."""
        room, _sockets = self._start("Alice", "AI-1", "AI-2")
        game = room.game
        game.wordlist.words = {"kass"}
        game.wordlist.strict = game.wordlist
        game.players[2].rack = list("kassiku")
        game.current_player_idx = 2

        async def overtaken(_seconds):
            room.record_move({"action": "challenge_accepted", "challenged": "AI-1"})

        with patch("server.app.asyncio.sleep", overtaken), self._no_next_turn():
            self._run(app_module._execute_ai_turn(room))
        self.assertEqual(room.move_history[-1]["action"], "challenge_accepted")
        self.assertEqual(game.players[2].score, 0)


class TestHint(_RoomScenario):
    """The button "Vihje" lays an allowed word on the board as a trial."""

    WORD = [(7, 7, "s"), (7, 8, "õ"), (7, 9, "i"), (7, 10, "m")]

    def _table(self, *names, **create_payload):
        room, ws = self._start(*names, **create_payload)
        room.game.wordlist.words = {"sõim", "ma"}
        room.game.wordlist.strict = room.game.wordlist
        room.game.current_player.rack = list("sõimaaa")
        return room, ws

    def _hint(self, ws, room, tiles=WORD, blanks=frozenset(), meanwhile=None):
        """Press the button; the search finds *tiles*, or nothing for None."""
        from server.app import _handle_hint

        def search(_board, rack, *_args):
            if meanwhile is not None:
                meanwhile()
            if tiles is None or rack.count("_") < len(blanks):
                return None
            return Move(list(tiles), words_formed=[], blanks=set(blanks))

        with patch("server.app.select_move", side_effect=search) as select:
            self._run(_handle_hint(ws, room))
        return select

    def test_lays_the_word_and_leaves_the_turn(self):
        room, ws = self._table("Alice", "Bob")
        select = self._hint(ws["Alice"], room)
        self.assertEqual(select.call_args.args[4], "easy")
        state = self._last_state(ws["Alice"])
        self.assertEqual(len(state["current_turn_tiles"]), 4)
        self.assertEqual([w["word"] for w in state["score_preview"]], ["SÕIM"])
        self.assertEqual(state["current_player_index"], 0)
        self.assertEqual(sorted(state["rack"]), ["a", "a", "a"])
        self.assertEqual(room.move_history, [])

    def test_takes_back_the_tiles_that_the_player_tried(self):
        room, ws = self._table("Alice", "Bob")
        room.game.place_tile(0, 0, 0)
        select = self._hint(ws["Alice"], room)
        board, rack = select.call_args.args[:2]
        self.assertIsNone(board[0][0])
        self.assertEqual(sorted(rack), sorted("sõimaaa"))
        self.assertIsNone(room.game.board[0][0])
        self.assertEqual(len(room.game.current_turn_tiles), 4)

    def test_blanks_only_when_no_word_goes_without_them(self):
        """A blank is worth keeping, and each one makes the search ten times longer."""
        room, ws = self._table("Alice", "Bob")
        room.game.current_player.rack = list("s_im_")
        select = self._hint(ws["Alice"], room, blanks={(7, 8)})
        racks = ["".join(call.args[1]) for call in select.call_args_list]
        self.assertEqual(racks, ["sim", "sim_"])
        self.assertEqual(room.game.blank_designations, {(7, 8): "õ"})
        self.assertEqual(room.game.current_player.rack, ["_"])

    def test_second_press_gives_the_same_word(self):
        """Otherwise the player could look through all the moves."""
        room, ws = self._table("Alice", "Bob")
        self._hint(ws["Alice"], room)
        select = self._hint(ws["Alice"], room, tiles=[(7, 7, "m"), (7, 8, "a")])
        select.assert_not_called()
        self.assertEqual(room.game.board[7][8], "õ")

    def test_no_word_found(self):
        room, ws = self._table("Alice", "Bob")
        room.game.place_tile(0, 0, 0)
        self._hint(ws["Alice"], room, tiles=None)
        self.assertEqual(len(self._frames(ws["Alice"], "no_hint")), 1)
        self.assertEqual(self._last_state(ws["Alice"])["current_turn_tiles"], [])
        self.assertEqual(self._frames(ws["Bob"], "no_hint"), [])

    def test_move_with_a_hint_is_marked(self):
        from server.app import _handle_commit_turn, _handle_pass_turn

        room, ws = self._table("Alice", "Bob")
        self._hint(ws["Alice"], room)
        self._run(_handle_commit_turn(ws["Alice"], room))
        self.assertTrue(room.move_history[-1]["hint"])
        self._run(_handle_pass_turn(ws["Bob"], room))
        self.assertNotIn("hint", room.move_history[-1])

    def test_mark_stays_when_the_player_takes_the_word_back(self):
        from server.app import _handle_pass_turn, _handle_recall_tiles

        room, ws = self._table("Alice", "Bob")
        self._hint(ws["Alice"], room)
        self._run(_handle_recall_tiles(ws["Alice"], room))
        self._run(_handle_pass_turn(ws["Alice"], room))
        self.assertTrue(room.move_history[-1]["hint"])

    def test_refused(self):
        room, ws = self._table("Alice", "Bob", hints=False)
        self._hint(ws["Alice"], room).assert_not_called()
        self.assertFalse(room.game.current_turn_tiles)
        self.assertEqual(len(self._frames(ws["Alice"], "error")), 1)

        room, ws = self._table("Alice", "Bob")
        self._hint(ws["Bob"], room).assert_not_called()
        self.assertEqual(len(self._frames(ws["Bob"], "error")), 1)

    def test_not_while_a_word_waits_for_approval(self):
        room, ws = self._table("Alice", "Bob")
        self._force(room, ws["Alice"])
        self._hint(ws["Bob"], room).assert_not_called()
        self.assertEqual(len(self._frames(ws["Bob"], "error")), 1)

    def test_time_runs_out_during_the_search(self):
        room, ws = self._table("Alice", "Bob")

        def timeout():
            room.game.next_player()
            room.record_move({"action": "pass", "player_name": "Alice", "seat": 0, "timeout": True})

        self._hint(ws["Alice"], room, meanwhile=timeout)
        self.assertFalse(room.game.current_turn_tiles)
        self.assertEqual(room.game.current_player_idx, 1)
        self._hint(ws["Bob"], room, tiles=None)  # Bob gets a search of his own
        self.assertEqual(len(self._frames(ws["Bob"], "no_hint")), 1)

    def test_state_tells_whether_hints_are_on(self):
        for wanted, payload in ((True, {}), (True, {"hints": True}), (False, {"hints": False})):
            room, ws = self._table("Alice", "Bob", **payload)
            self._run(room.broadcast_game_state())
            self.assertIs(self._last_state(ws["Bob"])["hints"], wanted)


class TestOneRoomPerConnection(_RoomScenario):
    """A second tap while the first game still starts must not seat a player twice.

    The player then saw the game of one room, but the server looked for it in
    the other one and answered every move with "Game not active".
    """

    def _dispatch(self, ws, room, **data):
        from server.app import _dispatch

        return self._run(_dispatch(ws, room, data))

    def test_new_room_replaces_the_seat_in_the_old_one(self):
        old, ws = self._start("Alice", "AI")
        new = self._dispatch(ws["Alice"], old, action="create_room", player_name="Alice")
        self.assertIsNot(new, old)
        self.assertIsNone(old.get_player_index(ws["Alice"]))

        ws["Alice"].send_json.reset_mock()
        self._run(old.broadcast_game_state())  # as after the computer's move
        ws["Alice"].send_json.assert_not_called()

    def test_joining_another_room_replaces_the_seat_too(self):
        old, ws = self._start("Alice", "AI")
        other = self._dispatch(_make_ws(), None, action="create_room", player_name="Bob")
        new = self._dispatch(
            ws["Alice"], old, action="join_room", room_code=other.code, player_name="Alice"
        )
        self.assertIs(new, other)
        self.assertIsNone(old.get_player_index(ws["Alice"]))

    def test_failed_attempt_keeps_the_seat(self):
        old, ws = self._start("Alice", "AI")
        same = self._dispatch(
            ws["Alice"], old, action="join_room", room_code="ZZZZ", player_name="Alice"
        )
        self.assertIs(same, old)
        self.assertEqual(old.get_player_index(ws["Alice"]), 0)


class TestDeadSocket(_RoomScenario):
    """A connection can die before the server hears about it."""

    def test_others_still_get_the_message(self):
        room, ws = self._start("Alice", "Bob")
        for error in (WebSocketDisconnect(1006), RuntimeError("websocket is closed")):
            with self.subTest(error=error):
                ws["Alice"].send_json.side_effect = error
                ws["Bob"].send_json.reset_mock()
                self._run(room.broadcast({"type": "chat"}))
                self._run(room.broadcast_game_state())
                self.assertEqual(ws["Bob"].send_json.call_count, 2)

    def test_the_next_game_starts_although_a_viewer_is_gone(self):
        room, ws = self._start("Alice", "Bob", "AI")
        room.game.game_over = True
        dispatch = app_module._dispatch
        self._run(dispatch(ws["Alice"], room, {"action": "play_again"}))
        ws["Bob"].send_json.side_effect = RuntimeError("websocket is closed")
        with patch(
            "server.app.GameState", side_effect=lambda num_players, **_: _create_game(num_players)
        ):
            self._run(dispatch(ws["Alice"], room, {"action": "start_game"}))
        self.assertTrue(self._frames(ws["Alice"], "game_started"))
        self.assertTrue(self._frames(ws["Alice"], "game_state"))

    def test_a_connection_that_dies_during_the_return_leaves_the_seat_free(self):
        room, ws = self._start("Alice", "Bob")
        self._leave(room, ws["Bob"])
        back = _make_ws()
        back.send_json.side_effect = RuntimeError("websocket is closed")
        data = {"action": "join_room", "room_code": room.code, "player_name": "Bob"}
        entered = self._run(app_module._dispatch(back, None, data))
        self.assertIs(entered, room)  # so the endpoint can clean the seat up


class _OneConnection(_RoomScenario):
    """One connection with the WebSocket class of the server, so that it fails as a real one does.

    After a failed send this class refuses each later read at once, and a text
    that UTF-8 cannot hold does not go out.
    """

    def _connection(self, *messages, closes_after=None):
        """A connection that sends these messages and closes after so many answers."""
        waiting = [{"type": "websocket.connect"}]
        waiting += [{"type": "websocket.receive", **message} for message in messages]
        self.answers = []

        async def receive():
            return waiting.pop(0) if waiting else {"type": "websocket.disconnect", "code": 1000}

        async def send(message):
            if message["type"] == "websocket.send":
                if closes_after is not None and len(self.answers) >= closes_after:
                    raise OSError("the page is closed")
                self.answers.append(json.loads(message["text"].encode()))

        return WebSocket({"type": "websocket", "path": "/ws", "headers": []}, receive, send)

    def _text(self, **data):
        return {"text": json.dumps(data)}


class TestReceiveLoop(_OneConnection):
    """The loop that reads the messages of one connection."""

    def test_it_ends_when_the_page_closes_before_the_answer(self):
        """It went on without a pause, and no other player got an answer any more."""
        create = self._text(action="create_room", player_name="Mari")
        ws = self._connection(create, self._text(action="no_such_action"), closes_after=1)
        endless = AssertionError("the loop answers a connection that is closed")
        real, calls = app_module._send_bad_request, []

        async def counted(*args):
            calls.append(args)
            if len(calls) > 3:
                raise endless
            await real(*args)

        with patch("server.app._send_bad_request", counted):
            self._run(app_module.websocket_endpoint(ws))
        room = app_module.room_manager.get_room(self.answers[0]["room_code"])
        self.addCleanup(room.cancel_removal)
        self.assertEqual(len(calls), 1)
        self.assertIsNone(room.players[0]["ws"])  # the seat is free for the return

    def test_it_goes_on_after_a_message_that_it_cannot_read(self):
        faulty = ({"text": "{"}, {"bytes": b"\x00"}, {"text": "[" * 200_000}, {"text": "[]"})
        ws = self._connection(*faulty, self._text(action="create_room", player_name="Mari"))
        self._run(app_module.websocket_endpoint(ws))
        types = [answer["type"] for answer in self.answers]
        self.assertEqual(types, ["error"] * len(faulty) + ["room_created"])
        app_module.room_manager.get_room(self.answers[-1]["room_code"]).cancel_removal()


class TestTextFromPlayers(_OneConnection):
    """What one player writes reaches all the others, so it must not break anything there."""

    HALF = "\\ud83d"  # the first half of an emoji, as JSON writes it

    def _talk(self, *messages):
        """Send the messages as raw JSON, and return the answers."""
        app_module.room_manager.rooms.clear()
        self._run(app_module.websocket_endpoint(self._connection(*({"text": m} for m in messages))))
        self.room = next(iter(app_module.room_manager.rooms.values()))
        self.addCleanup(self.room.cancel_removal)
        return self.answers

    def _create(self, name):
        return f'{{"action": "create_room", "public": true, "player_name": "{name}"}}'

    def test_half_an_emoji_in_a_name_does_not_stop_the_list_of_games(self):
        """The list could not be encoded, and nobody saw a public game until the next restart."""
        answers = self._talk(self._create("Ann" + self.HALF))
        self.assertEqual(answers[0]["type"], "room_created")
        self.assertEqual(answers[0]["players"], ["Ann"])
        self.room.players[0]["ws"] = object()  # the list shows a room while its host is there
        rooms = self._run(app_module.public_lobby())
        self.assertEqual([room["host"] for room in rooms["rooms"]], ["Ann"])
        json.dumps(rooms, ensure_ascii=False).encode()

    def test_the_seat_of_such_a_player_becomes_free(self):
        self._talk(self._create("Ann" + self.HALF))
        self.assertEqual(self.room.connected_count, 0)

    def test_half_an_emoji_in_any_other_text(self):
        chat = f'{{"action": "chat", "text": "Tere{self.HALF}!"}}'
        unknown = f'{{"action": "{self.HALF}"}}'
        code = f'{{"action": "join_room", "room_code": "{self.HALF}"}}'
        answers = self._talk(self._create("Ann"), chat, unknown, code)
        self.assertEqual(answers[1]["text"], "Tere!")
        self.assertEqual([answer["type"] for answer in answers[2:]], ["error", "error"])

    def test_a_whole_emoji_stays(self):
        family = "\U0001f468\u200d\U0001f469\u200d\U0001f467"
        chat = json.dumps({"action": "chat", "text": f"Tere {family}"})
        answers = self._talk(self._create("Ann \\ud83d\\ude00"), chat)
        self.assertEqual(answers[0]["players"], ["Ann \U0001f600"])
        self.assertEqual(answers[1]["text"], f"Tere {family}")

    def test_a_name_is_one_line_and_reads_in_one_direction(self):
        for name, shown in (
            ("a\u202eb\nc", "ab c"),
            ("  Jüri \t Õun ", "Jüri Õun"),
            ("\u2067\n", "x"),
            ("\U0001f468\u200d\U0001f469\u200d\U0001f467 Tamm",) * 2,  # one emoji of three parts
            ("می\u200cخواهم",) * 2,  # Persian needs the hidden mark
            ("Марія-Анна " * 9, "Марія-Анна Марія-Анн"),
        ):
            with self.subTest(name=name):
                cleaned = app_module._clean_player_name({"player_name": name}, "x")
                self.assertEqual(cleaned, shown)


class TestErrorMessages(unittest.TestCase):
    """Players read the errors, so all of them are in Estonian."""

    _ENGLISH = re.compile(
        r"\b(the|is|are|not|no|to|a|you|your|only|at|can|cannot|must|be|game|room|player|players"
        r"|tile|turn|hints|invalid|missing|unknown|message|request|join)\b",
        re.IGNORECASE,
    )

    @staticmethod
    def _sent_texts():
        """The text of every message given to _send_error, by its line in app.py."""
        tree = ast.parse(Path(app_module.__file__).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and getattr(node.func, "id", "") == "_send_error"):
                continue
            message = node.args[1]
            if isinstance(message, ast.Name) and message.id.startswith("_ERR_"):
                yield node.lineno, getattr(app_module, message.id)
            elif isinstance(message, ast.JoinedStr):
                yield node.lineno, "".join(
                    part.value for part in message.values if isinstance(part, ast.Constant)
                )
            elif isinstance(message, ast.Constant):
                yield node.lineno, message.value

    def test_every_error_is_in_estonian(self):
        texts = list(self._sent_texts())
        self.assertGreater(len(texts), 20)  # the search finds them at all
        english = [(line, text) for line, text in texts if self._ENGLISH.search(text)]
        self.assertEqual(english, [])

    def test_a_faulty_request_tells_the_player_and_the_developer(self):
        ws = AsyncMock()
        loop = asyncio.new_event_loop()  # asyncio.run() would take the loop of the other tests away
        self.addCleanup(loop.close)
        loop.run_until_complete(app_module._send_bad_request(ws, "Missing or invalid row or col"))
        frame = ws.send_json.call_args[0][0]
        self.assertEqual(frame["type"], "error")
        self.assertEqual(frame["message"], app_module._ERR_BAD_REQUEST)
        self.assertEqual(frame["detail"], "Missing or invalid row or col")


class TestStaticFiles(unittest.TestCase):
    def test_pictures_have_their_type(self):
        """The slim image of Python does not know .webp and called it a stream of bytes."""
        import mimetypes

        import server.app  # noqa: F401  (registers the type)

        with patch.object(mimetypes, "_db", None), patch.object(mimetypes, "knownfiles", []):
            server.app._register_types()
            self.assertEqual(mimetypes.guess_type("rag.webp")[0], "image/webp")


class TestSharedLink(unittest.TestCase):
    """What a network shows when somebody shares the address of the game or an invitation."""

    def _page(self, public_url):
        from server.app import first_page

        with patch.dict("os.environ", {"SCRABBLE_PUBLIC_URL": public_url}):
            response = asyncio.get_event_loop().run_until_complete(first_page())
        return response.body.decode()

    def _content(self, page, name):
        return re.search(rf'<meta (?:property|name)="{name}" content="([^"]*)"', page).group(1)

    def test_picture_has_a_full_address(self):
        for url in ("https://example.org/scrabble", "https://example.org/scrabble/"):
            with self.subTest(url=url):
                picture = self._content(self._page(url), "og:image")
                self.assertRegex(picture, r"^https://example\.org/scrabble/img/share\.jpg(\?|$)")

    def test_without_a_public_address_the_page_stays_as_it_is(self):
        page = Path(app_module.__file__).parent.parent / "web" / "index.html"
        self.assertEqual(self._page(""), page.read_text(encoding="utf-8"))

    def test_page_names_no_address_of_its_own(self):
        """The preview of an invitation would lead there, and lose the code of the room."""
        page = self._page("https://example.org/scrabble/")
        for tag in ('property="og:url"', 'rel="canonical"'):
            self.assertFalse(tag in page, tag)

    def test_every_picture_that_the_page_names_exists(self):
        web = Path(app_module.__file__).parent.parent / "web"
        head = self._page("").split("</head>")[0]
        pictures = set(re.findall(r'"(img/[^"?]+)', head))
        self.assertLessEqual({"img/icon.svg", "img/icon-180.png", "img/share.jpg"}, pictures)
        for picture in pictures:
            self.assertTrue((web / picture).is_file(), picture)


class TestSharedWordList(unittest.TestCase):
    def test_games_share_one_word_list(self):
        """Loading it takes seconds on a small server and stops everybody's game."""
        from server.app import _shared_wordlist

        _shared_wordlist.cache_clear()
        self.addCleanup(_shared_wordlist.cache_clear)
        with patch("server.app.make_wordlist", side_effect=MockWordList) as load:
            self.assertIs(_shared_wordlist(), _shared_wordlist())
        load.assert_called_once()

    def test_game_uses_the_word_list_it_is_given(self):
        words = MockWordList()
        with patch("game.state.make_wordlist") as load:
            game = GameState(num_players=2, wordlist=words)
        load.assert_not_called()
        self.assertIs(game.wordlist, words)


if __name__ == "__main__":
    unittest.main()
