"""Games that go on after a restart of the server."""

import asyncio
import itertools
import json
import os
import stat
import tempfile
import time
from unittest.mock import patch

import server.app as app_module
from game.domino import Pair
from game.form_card import Claim
from game.forms import FormIndex
from server import saved_games
from server.room import OpenMove
from server.serialization import serialize_game_over
from tests.test_server import _create_game, _make_ws, _RoomScenario


class _Restart(_RoomScenario):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "games.json")
        words = _create_game().wordlist  # the real list takes seconds to load
        for name, value in (
            ("_GAMES_FILE", self.path),
            ("_shared_wordlist", lambda: words),
            ("_shared_form_index", lambda: FormIndex.build({})),
        ):
            patcher = patch.object(app_module, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _stop(self, room, ws):
        """The server stops: it closes each connection, and then it writes the games."""
        for socket in ws.values():
            self._leave(room, socket)
        self._run(self._write())
        room.cancel_removal()

    async def _write(self):
        app_module._write_games()

    async def _read(self):
        app_module._read_games()

    def _start_again(self):
        """Return the rooms that the new server knows."""
        app_module.room_manager.rooms.clear()
        self._run(self._read())
        rooms = dict(app_module.room_manager.rooms)
        for room in rooms.values():
            self.addCleanup(room.cancel_removal)
        return rooms

    def _restart(self, room, ws):
        self._stop(room, ws)
        return self._start_again().get(room.code)

    def _return(self, room, name, token):
        ws = _make_ws()
        data = {"room_code": room.code, "player_name": name, "seat_token": token}
        self._run(app_module._handle_join_room(ws, data))
        return ws


class TestGamesAfterRestart(_Restart):
    def test_a_game_goes_on_where_it_was(self):
        room, ws = self._start("Mari", "Jüri", "AI")
        room.game.first_move = False
        room.game.board[7][7] = "a"
        room.game.blank_designations[(7, 7)] = "a"
        self._place(room, {(7, 8): "s", (7, 9): "t"})
        room.game.players[1].score = 31
        room.record_move({"action": "pass", "player_name": "AI", "seat": 2})
        before, tokens = room.game.snapshot(), [p.get("token") for p in room.players]

        again = self._restart(room, ws)
        self.assertIsNot(again, room)
        self.assertEqual(again.game.snapshot(), before)
        self.assertEqual(again.move_history, room.move_history)
        self.assertEqual((again.ai_players, again.started), ({2}, True))
        mari = self._return(again, "Mari", tokens[0])
        self.assertEqual(len(self._frames(mari, "reconnected")), 1)
        self.assertEqual(len(self._last_state(mari)["current_turn_tiles"]), 2)

    def test_every_kind_of_value_survives(self):
        room, ws = self._start("Mari", "Jüri")
        room.game.form_card = {"ad": Claim(0, "väil")}
        room.game.laid_pairs = [Pair("ka", 7, 7, True)]
        room.logged_words.add(("refused", "ks"))
        room.challenged_words.add("graan")
        room.game_time_limit, room.clock_remaining = 600, [599.5, -3.25]
        room.open_move = OpenMove(author=0, before=room.game.snapshot(), awaits={1})
        again = self._restart(room, ws)
        self.assertEqual(again.game.form_card, room.game.form_card)
        self.assertEqual(again.game.laid_pairs, room.game.laid_pairs)
        self.assertEqual(again.game.laid_pairs[0].squares, [(7, 7), (8, 7)])
        self.assertEqual(again.open_move, room.open_move)
        for name in ("logged_words", "challenged_words", "clock_remaining", "game_time_limit"):
            self.assertEqual(getattr(again, name), getattr(room, name), name)

    def test_the_waiting_room_keeps_its_host_and_settings(self):
        room, ws = self._waiting("Mari", "AI")
        room.public, room.kind, room.turn_time_limit = True, "domino", 60
        token = room.players[0]["token"]
        again = self._restart(room, ws)
        self.assertEqual((again.public, again.kind, again.turn_time_limit), (True, "domino", 60))
        mari = self._return(again, "Mari", token)
        self.assertTrue(self._frames(mari, "room_joined")[0]["is_host"])

    def test_who_looks_at_the_result_can_play_again(self):
        room, ws = self._start("Mari", "Jüri")
        tokens = [p["token"] for p in room.players]
        room.game.players[1].score = 31
        room.game.game_over = True
        result = serialize_game_over(room.game, room.time_penalties())

        again = self._restart(room, ws)
        pages = [self._return(again, p["name"], t) for p, t in zip(room.players, tokens)]
        for page in pages:
            self.assertEqual(self._frames(page, "game_over"), [result])
            self._run(app_module._handle_play_again(page, again))
        self.assertTrue(again.started)
        self.assertFalse(again.game.game_over)

    def test_a_restart_does_not_start_the_next_game(self):
        """Two have asked for it and the third looks at the result. The order must not matter."""
        for order in itertools.permutations(("Mari", "Jüri", "Muri")):
            with self.subTest(order=order):
                room, ws = self._start("Mari", "Jüri", "Muri")
                tokens = {p["name"]: p["token"] for p in room.players}
                room.game.game_over = True
                for name in ("Mari", "Jüri"):
                    self._run(app_module._handle_play_again(ws[name], room))
                tokens.update({p["name"]: p["token"] for p in room.players})
                again = self._restart(room, {name: ws[name] for name in order})
                self.assertFalse(again.started)
                for name in ("Mari", "Jüri"):
                    self._return(again, name, tokens[name])
                self.assertFalse(again.started)
                self.assertEqual(again.missing_for_rematch, ["Muri"])
                self._return(again, "Muri", tokens["Muri"])
                self.assertTrue(again.started)
                self.assertEqual(again.connected_count, 3)

    def test_a_room_without_the_time_when_it_became_empty_does_not_stop_the_start(self):
        room, ws = self._start("Mari", "Jüri")
        self._stop(room, ws)
        room.empty_since = None
        self._run(self._write())
        again = self._start_again()[room.code]
        self.assertAlmostEqual(again.empty_since, time.time(), delta=2)

    def test_a_finished_game_that_everybody_left_is_not_kept(self):
        room, ws = self._start("Mari", "Jüri")
        room.game.game_over = True
        for socket in ws.values():
            self._run(app_module._cleanup_connection(room, socket, on_purpose=True))
        self.assertIsNone(self._restart(room, {}))

    def test_the_time_of_an_empty_room_goes_on(self):
        room, ws = self._start("Mari", "Jüri")
        self._stop(room, ws)
        now = time.time()
        with patch("server.app.time.time", lambda: now + 5 * 60 * 60):
            again = self._start_again()[room.code]
        self.assertAlmostEqual(again.empty_since, now, delta=2)

    def test_a_room_whose_time_is_over_does_not_come_back(self):
        room, ws = self._start("Mari", "Jüri")
        self._stop(room, ws)
        now = time.time()
        with patch("server.app.time.time", lambda: now + 7 * 60 * 60):
            self.assertEqual(self._start_again(), {})


class TestSavedFile(_Restart):
    def test_nobody_else_can_read_the_file_and_it_goes_after_the_start(self):
        room, ws = self._start("Mari", "Jüri")
        self._stop(room, ws)
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
        self._start_again()
        self.assertEqual(os.listdir(os.path.dirname(self.path)), [])

    def test_the_file_does_not_tell_where_the_players_come_from(self):
        room, ws = self._start("Mari", "Jüri")
        room.address = "91.95.1.2"
        self._stop(room, ws)
        with open(self.path, encoding="utf-8") as file:
            self.assertNotIn("91.95", file.read())
        self.assertIsNone(self._start_again()[room.code].address)

    def test_without_games_there_is_no_file(self):
        app_module.room_manager.rooms.clear()
        self._run(self._write())
        self.assertFalse(os.path.exists(self.path))

    def _change(self, change):
        with open(self.path, encoding="utf-8") as file:
            data = json.load(file)
        change(data)
        with open(self.path, "w", encoding="utf-8") as file:
            json.dump(data, file)

    def test_a_game_of_another_version_is_dropped_and_not_misread(self):
        def another_format(data):
            data["format"] += 1

        def without_a_field_of_the_room(data):
            del data["rooms"][0]["room"]["public"]

        def with_an_unknown_field_of_the_game(data):
            data["rooms"][0]["game"]["weather"] = "rain"

        for change in (
            another_format,
            without_a_field_of_the_room,
            with_an_unknown_field_of_the_game,
        ):
            with self.subTest(change.__name__):
                room, ws = self._start("Mari", "Jüri")
                self._stop(room, ws)
                self._change(change)
                with self.assertLogs("server.saved_games", "WARNING"):
                    self.assertEqual(self._start_again(), {})
                self.assertFalse(os.path.exists(self.path))

    def test_the_server_starts_with_a_broken_file(self):
        for text in ("", "{", "[]", '{"format": 1}'):
            with self.subTest(text):
                with open(self.path, "w", encoding="utf-8") as file:
                    file.write(text)
                with self.assertLogs("server.saved_games", "WARNING"):
                    self.assertEqual(self._start_again(), {})
                self.assertFalse(os.path.exists(self.path))

    def test_a_file_that_cannot_be_deleted_is_not_used(self):
        """Every later start would bring the same old games back."""
        room, ws = self._start("Mari", "Jüri")
        self._stop(room, ws)
        with patch("server.saved_games.os.remove", side_effect=PermissionError):
            with self.assertLogs("server.saved_games", "WARNING"):
                self.assertEqual(self._start_again(), {})

    def test_one_room_that_cannot_be_written_does_not_cost_the_others(self):
        room, ws = self._start("Mari", "Jüri")
        broken = app_module.room_manager.create_room()
        broken.add_player("Kati", _make_ws())
        broken.kind = object()
        with self.assertLogs("server.saved_games", "WARNING"):
            self._stop(room, ws)
        self.assertEqual(list(self._start_again()), [room.code])

    def test_nothing_happens_without_a_path(self):
        saved_games.write(None, [])
        self.assertEqual(saved_games.read(None, new_game=None), [])


class TestServerThatStops(_Restart):
    def test_the_lifespan_reads_and_writes(self):
        room, ws = self._start("Mari", "Jüri")
        self._stop(room, ws)
        app_module.room_manager.rooms.clear()

        async def live():
            async with app_module._lifespan(app_module.app):
                known = list(app_module.room_manager.rooms)
                await asyncio.sleep(0)
            return known

        self.assertEqual(self._run(live()), [room.code])
        self.assertTrue(os.path.exists(self.path))
        app_module.room_manager.rooms[room.code].cancel_removal()
