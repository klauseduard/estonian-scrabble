"""What one visitor can take from the server, so that enough is left for the others."""

import asyncio
import re
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException, Request

import server.app as app_module
from game.ai_player import Move
from server import limits
from server.room import Room, RoomManager
from tests.test_server import _make_ws, _OneConnection, _RoomScenario


class TestPace(unittest.TestCase):
    def test_a_player_never_waits(self):
        pace = limits.Pace(now=0)
        self.assertEqual([pace.wait(now) for now in range(100)], [0] * 100)

    def test_a_burst_passes(self):
        pace = limits.Pace(now=0)
        self.assertEqual({pace.wait(0) for _ in range(limits.BURST)}, {0})

    def test_whoever_goes_on_is_slowed_down_to_the_limit(self):
        pace, now = limits.Pace(now=0), 0.0
        for _ in range(limits.BURST + 100):
            now += pace.wait(now)
        self.assertAlmostEqual(now, 100 / limits.MESSAGES_PER_SECOND)

    def test_after_a_rest_a_burst_passes_again(self):
        pace = limits.Pace(now=0)
        for _ in range(500):
            pace.wait(0)
        self.assertEqual(pace.wait(1000), 0)


class TestAddress(unittest.TestCase):
    def test_a_home_with_ipv6_counts_as_one(self):
        """A customer can get a whole network of these addresses, up to a /48."""
        first, second = "2606:4700:1:2::1", "2606:4700:1:3:aaaa::9"
        self.assertEqual(limits.address_of(first), limits.address_of(second))
        self.assertNotEqual(limits.address_of(first), limits.address_of("2606:4700:2:2::1"))

    def test_an_ipv4_address_counts_alone(self):
        self.assertNotEqual(limits.address_of("8.8.8.8"), limits.address_of("8.8.4.4"))

    def test_the_address_of_a_web_server_in_front_does_not_count(self):
        """All visitors would share the limit of one, if nobody told the server their addresses."""
        for host in ("172.18.0.1", "127.0.0.1", "192.168.1.5", "::1", "testclient", None):
            with self.subTest(host=host):
                self.assertIsNone(limits.address_of(host))


class TestPlacesForRooms(unittest.TestCase):
    def setUp(self):
        self.rooms = RoomManager()

    def _room(self, address="a", empty_since=None):
        room = self.rooms.create_room(address)
        room.empty_since = empty_since
        return room

    @patch.object(limits, "ROOMS_PER_ADDRESS", 2)
    def test_the_room_that_is_empty_longest_makes_place(self):
        kept, oldest = self._room(empty_since=20), self._room(empty_since=10)
        other = self._room(address="b", empty_since=1)
        new = self._room()
        self.assertEqual(set(self.rooms.rooms), {kept.code, other.code, new.code})
        self.assertNotIn(oldest.code, self.rooms.rooms)

    @patch.object(limits, "ROOMS_PER_ADDRESS", 2)
    def test_no_room_with_people_makes_place(self):
        self._room(), self._room()
        self.assertIsNone(self.rooms.create_room("a"))
        self.assertIsNotNone(self.rooms.create_room("b"))
        self.assertIsNotNone(self.rooms.create_room(None))  # unknown: only the common limit

    @patch.object(limits, "ROOMS", 2)
    def test_the_server_has_a_limit_too(self):
        old, full = self._room(address="a", empty_since=5), self._room(address="b")
        new = self._room(address="c")
        self.assertEqual(set(self.rooms.rooms), {full.code, new.code})
        self.assertIsNone(self.rooms.create_room("d"))
        self.assertNotIn(old.code, self.rooms.rooms)

    @patch.object(limits, "ROOMS", 4)
    def test_whoever_has_the_most_rooms_makes_place_first(self):
        """Many rooms of one visitor must not push out the game of another."""
        alone = self._room(address="a", empty_since=1)
        many = [self._room(address="b", empty_since=since) for since in (9, 8, 7)]
        self._room(address="c")
        self.assertIn(alone.code, self.rooms.rooms)
        self.assertNotIn(many[2].code, self.rooms.rooms)

    def test_a_removed_room_cannot_remove_a_later_one(self):
        async def scenario():
            room = self.rooms.create_room()
            room.schedule_removal(0.01, lambda: self.rooms.remove_room(room.code))
            self.rooms.remove_room(room.code)
            with patch("server.room._generate_room_code", return_value=room.code):
                later = self.rooms.create_room()
            await asyncio.sleep(0.03)
            return later

        loop = asyncio.new_event_loop()  # asyncio.run() would take the loop of the other tests away
        self.addCleanup(loop.close)
        later = loop.run_until_complete(scenario())
        self.assertIs(self.rooms.get_room(later.code), later)


class TestRoomsOfOnePlayer(_RoomScenario):
    def _send(self, ws, room, action, **data):
        return self._run(app_module._dispatch(ws, room, {"action": action, **data}))

    def _is_there(self, room):
        self.addCleanup(room.cancel_removal)
        return app_module.room_manager.get_room(room.code) is room

    def test_a_player_who_finds_no_place_reads_why(self):
        app_module.room_manager.rooms.clear()
        ws = _make_ws()
        with patch.object(limits, "ROOMS", 0):
            self.assertIsNone(self._send(ws, None, "create_room", player_name="Mari"))
        self.assertEqual(self._frames(ws, "error")[-1]["message"], app_module._ERR_TOO_MANY_GAMES)

    def test_a_game_waits_for_the_return_that_the_page_promises(self):
        """The page tells whoever leaves that the code and the name open the game again."""
        room, ws = self._start("Mari", "AI")
        self._send(ws["Mari"], room, "leave_room")
        self.addCleanup(room.cancel_removal)
        _back, joined = self._join(room, "Mari")
        self.assertIs(joined, room)

    @patch.object(limits, "PUBLIC_PER_ADDRESS", 2)
    def test_one_address_cannot_fill_the_list_of_public_games(self):
        app_module.room_manager.rooms.clear()
        for address, name in (
            ("a", "1"),
            ("a", "2"),
            ("a", "3"),
            ("b", "4"),
            (None, "5"),
            (None, "6"),
            (None, "7"),
        ):
            room = app_module.room_manager.create_room(address)
            room.public = True
            room.add_player(name, _make_ws())
        hosts = [room["host"] for room in self._run(app_module.public_lobby())["rooms"]]
        self.assertEqual(hosts, ["1", "2", "4", "5", "6", "7"])


class TestConnections(_OneConnection):
    def _connect(self, *messages, host="8.8.8.8"):
        ws = self._connection(*messages)
        ws.scope["client"] = (host, 1234)
        self._run(app_module.websocket_endpoint(ws))

    def test_too_many_of_one_address_read_why(self):
        with patch.dict(app_module._connections, {"8.8.8.8": limits.CONNECTIONS_PER_ADDRESS}):
            self._connect(self._text(action="create_room", player_name="Mari"))
            texts = [answer["message"] for answer in self.answers]
            self.assertEqual(texts, [app_module._ERR_TOO_MANY_CONNECTIONS])
            self._connect(self._text(action="create_room", player_name="Mari"), host="8.8.4.4")
            self.assertEqual(self.answers[0]["type"], "room_created")
        app_module.room_manager.get_room(self.answers[0]["room_code"]).cancel_removal()

    def test_a_connection_that_ends_makes_place(self):
        for _ in range(3):
            self._connect(self._text(action="no_such_action"))
        self.assertFalse(app_module._connections)

    def test_a_flood_is_slowed_down(self):
        sleeps = []

        async def sleep(seconds):
            sleeps.append(seconds)

        few = [self._text(action="no_such_action")] * 10
        with patch("server.app.asyncio.sleep", sleep):
            self._connect(*few)
            self.assertEqual(sleeps, [])
            self._connect(*few * 20)
        self.assertGreater(sum(sleeps), 5)

    def test_a_request_with_a_long_body_is_refused(self):
        def request(body):
            parts = [
                {"type": "http.request", "body": body[i : i + 1000], "more_body": True}
                for i in range(0, len(body), 1000)
            ] + [{"type": "http.request", "body": b""}]

            async def receive():
                return parts.pop(0)

            return Request({"type": "http", "method": "POST", "headers": []}, receive)

        read = app_module._small_json
        self.assertEqual(self._run(read(request(b'{"room_code": "ABCD"}'))), {"room_code": "ABCD"})
        for body, status in ((b"x" * 100_000, 413), (b"{", 400), (b"[]", 400)):
            with self.subTest(status=status, body=body[:3]), self.assertRaises(HTTPException) as e:
                self._run(read(request(body)))
            self.assertEqual(e.exception.status_code, status)


class TestRoomCodes(_RoomScenario):
    """A code has four letters, so a script could try all of them."""

    def setUp(self):
        self._patch("_guesses", limits.Allowance(1 / 3, limits.CONNECTIONS_PER_ADDRESS))
        self.now = 0
        self._patch("_now", lambda: self.now)

    def _patch(self, name, value):
        patcher = patch.object(app_module, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _try(self, code, host="8.8.8.8", **data):
        ws = _make_ws()
        ws.client.host = host
        self._run(
            app_module._dispatch(
                ws, None, {"action": "join_room", "room_code": code, "player_name": "Mari", **data}
            )
        )
        return ws.send_json.call_args[0][0].get("code")

    def test_a_person_may_mistype_the_code(self):
        room, _ws = self._waiting("Jüri")
        for _ in range(5):
            self.assertEqual(self._try("ZZZZ"), "room_not_found")
        self.assertNotIn(self._try(room.code), ("room_not_found", "too_many_codes"))

    def test_after_many_wrong_codes_the_right_one_does_not_open_either(self):
        """Otherwise the difference would tell a script which code is right."""
        room, _ws = self._waiting("Jüri")
        self._use_up_the_codes()
        self.assertEqual(self._try("ZZZZ"), "too_many_codes")
        self.assertEqual(self._try(room.code), "too_many_codes")
        self.assertNotEqual(self._try(room.code, host="8.8.4.4"), "too_many_codes")
        self.now = 60
        self.assertNotEqual(self._try(room.code), "too_many_codes")

    def _use_up_the_codes(self):
        for _ in range(limits.CONNECTIONS_PER_ADDRESS + 1):
            self._try("ZZZZ")

    def test_a_player_returns_to_the_own_seat_while_a_neighbour_guesses(self):
        """A school or a mobile operator puts many people behind one address."""
        room, ws = self._waiting("Mari")
        token = room.players[0]["token"]
        self._use_up_the_codes()
        self.assertEqual(self._try(room.code, seat_token="false"), "too_many_codes")
        self.assertNotEqual(self._try(room.code, seat_token=token), "too_many_codes")

    def test_a_restart_of_the_server_does_not_use_up_the_codes_of_a_class(self):
        """Each open page then asks by itself for a room that is gone."""
        for _ in range(limits.CONNECTIONS_PER_ADDRESS - 2):
            self._try("ZZZZ")
        room, _ws = self._waiting("Jüri")
        self.assertNotEqual(self._try(room.code), "too_many_codes")

    def test_the_count_forgets_an_address_that_has_rested(self):
        allowance = limits.Allowance(per_second=1 / 3, burst=60)
        for i in range(5000):
            allowance.count(f"8.8.{i // 250}.{i % 250}", now=i)
        self.assertLess(len(allowance), 1200)


class TestWordsForTheLog(_RoomScenario):
    """Seven letters have thousands of orders, and a script could try them all."""

    def setUp(self):
        for name, value in (
            ("_words_to_log", limits.Allowance(limits.WORDS_PER_DAY / 86400, limits.WORDS_PER_DAY)),
            ("word_log", MagicMock()),
            ("_now", lambda: self.now),
        ):
            patcher = patch.object(app_module, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.now = 0

    def _log(self, address, words):
        """Refuse *words* in a new room of *address*, and return those that the file got."""
        app_module.word_log.reset_mock()
        app_module._log_words(Room("TEST", address), "refused", words)
        return [w for call in app_module.word_log.add.call_args_list for w in call.args[1]]

    def test_one_address_fills_only_its_own_share(self):
        many = [f"sõna{i}" for i in range(limits.WORDS_PER_DAY + 50)]
        self.assertAlmostEqual(len(self._log("8.8.8.8", many)), limits.WORDS_PER_DAY, delta=1)
        self.assertEqual(self._log("8.8.8.8", ["raoke"]), [], "a new room does not help")
        self.assertEqual(self._log("8.8.4.4", ["raoke"]), ["raoke"])
        self.assertEqual(self._log(None, ["raoke"]), ["raoke"], "nobody knows whose it is")
        self.now = 86400
        self.assertEqual(self._log("8.8.8.8", ["raoke"]), ["raoke"])

    def test_a_word_that_stands_twice_in_a_move_is_logged_once(self):
        self.assertEqual(self._log("8.8.8.8", ["ks", "ks"]), ["ks"])


class TestAnswersToTheBrowser(_RoomScenario):
    def _get(self, path):
        """Ask the whole application, with everything that stands before the routes."""
        answer = {}

        async def receive():
            return {"type": "http.request", "body": b""}

        async def send(message):
            if message["type"] == "http.response.start":
                answer["status"] = message["status"]
                answer["headers"] = {k.decode(): v.decode() for k, v in message["headers"]}

        scope = {"type": "http", "method": "GET", "path": path, "raw_path": path.encode()}
        scope |= {"query_string": b"", "headers": [], "scheme": "http", "root_path": ""}
        self._run(app_module.app(scope | {"client": None, "server": None}, receive, send))
        return answer

    def test_every_answer_tells_the_browser_what_the_page_may_do(self):
        for path in ("/", "/js/app.js", "/lobby", "/admin", "/no-such-page"):
            with self.subTest(path=path):
                headers = self._get(path)["headers"]
                policy = headers["content-security-policy"]
                self.assertIn("default-src 'self'", policy)
                self.assertIn("frame-ancestors 'none'", policy)
                self.assertNotIn("unsafe", policy)
                self.assertEqual(headers["x-content-type-options"], "nosniff")

    def test_the_server_does_not_describe_itself(self):
        for path in ("/docs", "/redoc", "/openapi.json"):
            self.assertEqual(self._get(path)["status"], 404)

    def test_each_letter_of_a_name_has_a_font(self):
        """The browser takes a letter from the last file whose rule names it.

        The second rule names Œ, but its file does not hold it, so without the
        first rule that letter would come from another font.
        """
        css = (app_module._WEB_DIR / "css" / "fonts.css").read_text(encoding="utf-8")
        latin, extended = css.split("@font-face")[1:3]
        for letters, rule in (("aõäöüŒœı–„“", latin), ("šžŠŽāł", extended)):
            ranges = re.findall(r"U\+([0-9A-F]+)(?:-([0-9A-F]+))?", rule)
            for letter in letters:
                with self.subTest(letter=letter):
                    self.assertTrue(
                        any(int(a, 16) <= ord(letter) <= int(b or a, 16) for a, b in ranges)
                    )

    def test_a_font_has_its_type(self):
        self.assertEqual(
            self._get("/fonts/noto-sans-latin.woff2")["headers"]["content-type"], "font/woff2"
        )

    def test_the_pages_load_nothing_from_elsewhere(self):
        """The browser would refuse it, and another company would see who plays."""
        root = Path(app_module.__file__).parent.parent
        for name in ("web/index.html", "server/admin.html"):
            text = (root / name).read_text(encoding="utf-8")
            loaded = re.findall(r"<(?:script|link|img)[^>]*?(?:src|href)=\"([^\"]+)\"", text)
            self.assertTrue(loaded)
            self.assertEqual([x for x in loaded if x.startswith(("http", "//"))], [])
            self.assertEqual(re.findall(r"<style|<script>|\son[a-z]+=\"|\sstyle=\"", text), [])


class TestSearchOfTheComputer(_RoomScenario):
    def _computer_turn(self, room):
        with patch("server.app.asyncio.sleep", AsyncMock()):
            self._run(app_module._execute_ai_turn(room))

    def test_no_search_for_a_room_without_people(self):
        room, ws = self._start("Mari", "AI")
        room.game.current_player_idx = 1
        self._leave(room, ws["Mari"])
        with patch("server.app.select_move") as search:
            self._computer_turn(room)
        search.assert_not_called()
        self.assertEqual(room.move_history, [])
        self.addCleanup(room.cancel_removal)

        with patch("server.app._execute_ai_turn", new=MagicMock(return_value=None)) as turn:
            with patch("server.app.asyncio.ensure_future"):
                self._join(room, "Mari")
        turn.assert_called_once()  # the computer plays when somebody is back

    def test_one_search_at_a_time(self):
        running, most = 0, 0

        async def scenario():
            async def search(*_args):
                nonlocal running, most
                running += 1
                most = max(most, running)
                await asyncio.sleep(0.005)
                running -= 1

            rooms = [self._a_game() for _ in range(4)]
            with patch("server.app._run_search", search):
                await asyncio.gather(
                    *(app_module._choose_move(room, "easy", lambda: True) for room in rooms)
                )

        self._run(scenario())
        self.assertEqual(most, 1)

    def test_a_player_who_comes_and_goes_does_not_multiply_the_searches(self):
        room, _ws = self._start("Mari", "AI")
        room.game.current_player_idx = 1
        room.game.wordlist.strict = room.game.wordlist
        searches = []

        async def scenario():
            with patch("server.app.asyncio.sleep", AsyncMock()):
                await asyncio.gather(*(app_module._execute_ai_turn(room) for _ in range(5)))

        with patch("server.app.select_move", side_effect=lambda *a: searches.append(a)):
            self._run(scenario())
        self.assertEqual(len(searches), 1)
        self.assertEqual([move["action"] for move in room.move_history], ["pass"])

    def test_a_second_request_for_a_hint_does_not_spoil_the_first(self):
        """After a reload during the search the player asks again."""
        room, ws = self._start("Mari", "Jüri")
        room.game.wordlist.strict = room.game.wordlist
        room.game.wordlist.words = {"kass"}
        room.game.players[0].rack = list("kasstel")
        moves = [Move(tiles=[(7, 7 + i, x) for i, x in enumerate("kass")], words_formed=["kass"])]

        async def scenario():
            hint = {"action": "hint"}
            await asyncio.gather(*(app_module._dispatch(ws["Mari"], room, hint) for _ in range(3)))

        with patch("server.app.select_move", side_effect=lambda *a: moves.pop()):
            self._run(scenario())
        self.assertEqual(len(room.game.current_turn_tiles), 4)
        self.assertEqual(self._frames(ws["Mari"], "error"), [])

    def _a_game(self):
        room = app_module.Room("ABCD")
        room.add_player("Mari", _make_ws())
        room.game = MagicMock(board=[[None]], first_move=True, supply=[], form_card={})
        room.game.current_player.rack = ["a"]
        return room

    def _blanks_tried(self, *found):
        """With how many blanks the computer searches each time, when the searches find this."""
        room, _ws = self._start("Mari", "AI")
        room.game.current_player_idx = 1
        room.game.players[1].rack = list("aks__")
        room.game.wordlist.strict = room.game.wordlist  # the mock has no strict variant
        racks, results = [], list(found)

        def search(_board, rack, *_rest):
            racks.append(rack.count("_"))
            return results.pop(0)

        with patch("server.app.select_move", search), patch("server.app._lay_tiles"):
            with patch("server.app._maybe_run_ai_turn", AsyncMock()):
                self._computer_turn(room)
        return racks

    def test_the_computer_uses_one_blank_in_a_move(self):
        """A search with two takes ten times longer, and the others wait for it."""
        move = Move(tiles=[(7, 7, "a")], words_formed=["a"])
        self.assertEqual(self._blanks_tried(move), [1])

    def test_it_tries_two_before_it_passes(self):
        self.assertEqual(self._blanks_tried(None, None), [1, 2])


if __name__ == "__main__":
    unittest.main()
