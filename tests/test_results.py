"""The best results: the file, the tables, and how a result of a game gets there."""

import json
import os
import tempfile
import unittest
from unittest.mock import patch

import server.app as app_module
from server.results import SHOWN, Results
from tests.test_server import _make_ws, _RoomScenario


def _result(score, kind="classic", players=2, **more):
    against = {"people": 0, "easy": 0, "strong": 1}
    return {"kind": kind, "players": players, "score": score, "against": against, **more}


class _WithFile(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "deeper", "results.jsonl")

    def _lines(self):
        with open(self.path, encoding="utf-8") as f:
            return [json.loads(line) for line in f]


class TestResults(_WithFile):
    def test_without_a_file_nothing_is_offered(self):
        results = Results(None)
        self.assertIsNone(results.place_of(_result(400)))
        self.assertIsNone(results.add(_result(400), "Mari"))
        self.assertEqual(results.tables(), {})

    def test_the_best_stand_first_and_the_older_of_two_equal_ones(self):
        results = Results(self.path)
        for name, score in (("A", 200), ("B", 300), ("C", 200)):
            results.add(_result(score), name)
        self.assertEqual([r["name"] for r in results.tables()["classic"]["2"]], ["B", "A", "C"])
        self.assertEqual(results.place_of(_result(200)), 4)
        self.assertEqual(results.place_of(_result(301)), 1)

    def test_each_kind_and_each_number_of_players_has_its_own_table(self):
        results = Results(self.path)
        results.add(_result(400, players=2), "A")
        results.add(_result(180, players=4), "B")
        results.add(_result(500, kind="forms"), "C")
        tables = results.tables()
        self.assertEqual(
            {k: sorted(v) for k, v in tables.items()}, {"classic": ["2", "4"], "forms": ["2"]}
        )
        self.assertEqual(results.place_of(_result(100, players=3)), 1)

    def test_only_some_are_shown_and_the_file_keeps_all(self):
        results = Results(self.path)
        for score in range(100, 100 + SHOWN):
            self.assertIsNotNone(results.add(_result(score), "A"))
        self.assertIsNone(results.place_of(_result(50)))
        self.assertEqual(results.add(_result(900), "B"), 1)
        shown = results.tables()["classic"]["2"]
        self.assertEqual((len(shown), shown[-1]["score"]), (SHOWN, 101))
        self.assertEqual(len(self._lines()), SHOWN + 1)

    def test_the_file_knows_the_day_and_the_tables_do_not_tell_it(self):
        results = Results(self.path)
        results.add(_result(400), "Mari")
        self.assertRegex(self._lines()[0]["day"], r"^\d{4}-\d\d-\d\d$")
        self.assertEqual(set(results.tables()["classic"]["2"][0]), {"name", "score", "against"})
        self.assertEqual(
            set(results.everything()[0]), {"id", "kind", "players", "name", "score", "against"}
        )

    def test_they_survive_a_restart_and_a_broken_line(self):
        Results(self.path).add(_result(400), "Mari")
        with open(self.path, "a", encoding="utf-8") as f:
            f.write('{"kind": "clas\n[]\n{"kind": "classic"}\n')
        again = Results(self.path)
        self.assertEqual(again.tables()["classic"]["2"][0]["name"], "Mari")
        again.add(_result(300), "Jüri")
        with open(self.path, "a", encoding="utf-8") as f:
            f.write('{"kind": "clas')  # and here the line has no end
        again.add(_result(200), "Muri")
        self.assertEqual(len(Results(self.path).everything()), 3)

    def test_a_line_can_break_off_inside_a_letter(self):
        """The disk is full after the first byte of the ü; the server must still start."""
        Results(self.path).add(_result(400), "Jüri")
        with open(self.path, "rb") as f:
            line = f.read()
        with open(self.path, "ab") as f:
            f.write(line[: line.index("ü".encode()) + 1])
        with self.assertLogs("server.results", "WARNING"):
            again = Results(self.path)
        self.assertEqual([r["name"] for r in again.everything()], ["Jüri"])
        again.add(_result(300), "Tõnu")
        with self.assertLogs("server.results", "WARNING"):
            names = [r["name"] for r in Results(self.path).everything()]
        self.assertEqual(names, ["Tõnu", "Jüri"])

    def test_one_can_be_removed_for_good(self):
        results = Results(self.path)
        results.add(_result(400), "Mari")
        results.add(_result(300), "Halb nimi")
        bad = next(r["id"] for r in results.everything() if r["name"] == "Halb nimi")
        self.assertTrue(results.remove(bad))
        self.assertFalse(results.remove(bad))
        for one in (results, Results(self.path)):
            self.assertEqual([r["name"] for r in one.everything()], ["Mari"])

    def test_what_could_not_be_written_is_not_shown_either(self):
        results = Results(self.path)
        with (
            patch("builtins.open", side_effect=OSError("disk full")),
            self.assertLogs("server.results", "WARNING"),
        ):
            self.assertIsNone(results.add(_result(400), "Mari"))
        self.assertEqual(results.tables(), {})

    def test_a_full_file_takes_no_more(self):
        results = Results(self.path, max_bytes=10)
        self.assertEqual(results.add(_result(400), "Mari"), 1)
        self.assertIsNone(results.place_of(_result(500)))
        self.assertIsNone(results.add(_result(500), "Mari"))


class TestResultOfAGame(_WithFile, _RoomScenario):
    def setUp(self):
        super().setUp()
        self.results = Results(self.path)
        patcher = patch.object(app_module, "results", self.results)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _finish(self, room, *scores):
        for player, score in zip(room.game.players, scores):
            player.score = score
        room.game.game_over = True
        self._run(app_module._go_on(room))

    def _offers(self, ws):
        return [frame["place"] for frame in self._frames(ws, "result_offer")]

    def _add(self, room, ws, name="Mari"):
        action = {"action": "add_result", "player_name": name}
        self._run(app_module._dispatch(ws, room, action))
        return self._frames(ws, "result_added")

    def test_each_person_is_asked_and_the_computer_is_not_in_the_table(self):
        room, ws = self._start("Mari", "Jüri", "AI")
        self._finish(room, 120, 150, 400)
        self.assertEqual((self._offers(ws["Mari"]), self._offers(ws["Jüri"])), ([1], [1]))
        self.assertEqual(self.results.tables(), {})  # nobody has agreed yet
        self.assertEqual(self._add(room, ws["Jüri"], "Jüri")[0]["place"], 1)
        table = self.results.tables()["classic"]["3"]
        against = {"people": 1, "easy": 1, "strong": 0}
        self.assertEqual(table, [{"name": "Jüri", "score": 150, "against": against}])

    def test_a_result_is_added_once_and_under_the_name_that_the_player_wants(self):
        room, ws = self._start("Mängija", "AI")
        self._finish(room, 250, 200)
        for name in ("", "   ", 7):
            self.assertEqual(self._add(room, ws["Mängija"], name), [])
        self.assertEqual(len(self._add(room, ws["Mängija"], " Mari\n ")), 1)
        self._add(room, ws["Mängija"], "Mari")
        self.assertEqual([r["name"] for r in self.results.everything()], ["Mari"])

    def test_who_asked_for_a_hint_is_not_asked(self):
        room, ws = self._start("Mari", "Jüri")
        room.record_move({"action": "pass", "player_name": "Mari", "seat": 0, "hint": True})
        self._finish(room, 300, 200)
        self.assertEqual((self._offers(ws["Mari"]), self._offers(ws["Jüri"])), ([], [1]))
        self.assertEqual(self._add(room, ws["Mari"]), [])

    def test_no_points_are_no_result(self):
        room, ws = self._start("Mari", "Jüri")
        self._finish(room, 0, -13)
        self.assertEqual((self._offers(ws["Mari"]), self._offers(ws["Jüri"])), ([], []))

    def test_nobody_can_add_before_the_end(self):
        room, ws = self._start("Mari", "Jüri")
        room.game.players[0].score = 300
        self.assertEqual(self._add(room, ws["Mari"]), [])

    def test_there_is_still_time_when_the_other_wants_to_play_again(self):
        room, ws = self._start("Mari", "Jüri")
        self._finish(room, 300, 200)
        self._run(app_module._dispatch(ws["Mari"], room, {"action": "play_again"}))
        self.assertEqual(len(self._add(room, ws["Jüri"], "Jüri")), 1)

    def test_who_comes_back_to_the_result_is_asked_again_but_not_after_adding(self):
        room, ws = self._start("Mari", "Jüri")
        token = room.players[0]["token"]
        self._finish(room, 300, 200)

        def come_back(old):
            self._leave(room, old)
            page = _make_ws()
            data = {"room_code": room.code, "player_name": "Mari", "seat_token": token}
            self._run(app_module._handle_join_room(page, data))
            return page

        again = come_back(ws["Mari"])
        self.assertEqual(self._offers(again), [1])
        self.assertEqual(len(self._add(room, again)), 1)
        self.assertEqual(self._offers(come_back(again)), [])

    def test_the_page_gets_the_tables(self):
        self.results.add(_result(400), "Mari")
        self.assertEqual(self._run(app_module.best_results()), {"tables": self.results.tables()})
