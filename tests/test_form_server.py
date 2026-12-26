"""Tests for the form game on the server: the switch, the supply, the claims, the computer."""

import unittest
from unittest.mock import AsyncMock, patch

from game.dawg import Dawg
from game.form_card import FIELD_POINTS, Claim
from game.forms import FIELDS, FormIndex, FormIndexUnavailableError, Reading
from game.state import GameState
from server import app as app_module
from tests.test_form_game import FULL_SET, all_tiles, give_racks
from tests.test_server import MockWordList, _make_ws, _RoomScenario

INDEX = FormIndex.build(
    {
        "maja": {Reading("maja", f"sg {case}") for case in ("n", "g", "p")},
        "majaga": {Reading("maja", "sg kom")},
        "šokk": {Reading("šokk", "sg n")},
        "kass": {Reading("kass", "sg n")},
        "väil": {Reading("väil", "sg n"), Reading("väi", "sg ad")},
        "väi": {Reading("väi", "sg n"), Reading("väi", "sg g")},
        "toob": {Reading("tooma", "b")},
    }
)


def setUpModule():
    patcher = patch("server.app._shared_form_index", return_value=INDEX)
    patcher.start()
    unittest.addModuleCleanup(patcher.stop)


class _FormScenario(_RoomScenario):
    def _form_game(self, *names, words=("maja", "majaga", "šokk"), racks=(), **create_payload):
        """A started form game; the racks are given, the rest is in the bag."""
        with patch("server.app._shared_form_index", return_value=INDEX):
            room, ws = self._start(*names, kind="forms", **create_payload)
        words_known = MockWordList()
        words_known.words = set(words)
        words_known.dawg = Dawg.build(sorted(words))  # the search needs it to use the supply
        words_known.strict = words_known
        room.game = GameState(num_players=len(names), wordlist=words_known, form_index=INDEX)
        for player, name in zip(room.game.players, names):
            player.name = name
        give_racks(room.game, racks)
        return room, ws

    def _send(self, ws, room, **message):
        with patch("server.app._maybe_run_ai_turn", AsyncMock()):
            self._run(app_module._dispatch(ws, room, message))

    def _lay(self, ws, room, word, row=7, col=4):
        game = room.game
        for i, letter in enumerate(word):
            if game.board[row][col + i] is not None:
                continue
            if letter in game.current_player.rack:
                idx = game.current_player.rack.index(letter)
                self._send(ws, room, action="place_tile", row=row, col=col + i, tile_idx=idx)
            else:
                self._send(
                    ws, room, action="place_supply_tile", row=row, col=col + i, letter=letter
                )


class TestSwitch(_FormScenario):
    def _create(self, **payload):
        ws = _make_ws()
        with patch("server.app._shared_form_index", return_value=INDEX):
            room = self._run(
                app_module._handle_create_room(ws, {"player_name": "Alice", **payload})
            )
        return room, ws

    def test_a_game_is_classic_unless_its_creator_asks(self):
        room, ws = self._create()
        self.assertEqual(room.kind, "classic")
        self.assertEqual(self._frames(ws, "room_created")[0]["kind"], "classic")

    def test_everybody_in_the_waiting_room_hears_which_game_it_is(self):
        room, ws = self._create(kind="forms")
        self.assertEqual(self._frames(ws, "room_created")[0]["kind"], "forms")
        bob, _room = self._join(room, "Bob")
        self.assertEqual(self._frames(bob, "room_joined")[0]["kind"], "forms")

    def test_the_list_of_public_games_says_it_too(self):
        app_module.room_manager.rooms.clear()
        self._create(kind="forms", public=True)
        self.assertEqual(self._run(app_module.public_lobby())["rooms"][0]["kind"], "forms")

    def test_the_started_game_follows_the_switch_and_so_does_the_next_one(self):
        with (
            patch("server.app._shared_form_index", return_value=INDEX),
            patch("server.app._shared_wordlist", return_value=MockWordList()),
            patch("server.app._maybe_run_ai_turn", AsyncMock()),
        ):
            for kind in ("forms", "domino", "classic"):
                room, ws = self._create(kind=kind)
                self._join(room, "Bob")
                self._run(app_module._handle_start_game(ws, room))
                self.assertEqual(room.game.form_index is INDEX, kind == "forms")
                self.assertEqual(self._last_state(ws)["kind"], kind)
                room.open_rematch()
                self.assertEqual(room.kind, kind)

    def test_a_kind_that_does_not_exist_is_a_bad_request(self):
        app_module.room_manager.rooms.clear()
        for kind in ("tetris", None, 7, ["forms"]):
            room, ws = self._create(kind=kind)
            self.assertIsNone(room, kind)
            self.assertEqual(len(self._frames(ws, "error")), 1)
        self.assertEqual(app_module.room_manager.rooms, {})

    def test_a_page_from_before_doomino_still_gets_its_game(self):
        """A tab that stayed open over the update sends and reads the older field."""
        with (
            patch("server.app._shared_form_index", return_value=INDEX),
            patch("server.app._shared_wordlist", return_value=MockWordList()),
            patch("server.app._maybe_run_ai_turn", AsyncMock()),
        ):
            for wanted, kind in ((True, "forms"), (False, "classic")):
                room, ws = self._create(form_game=wanted)
                self.assertEqual(room.kind, kind)
                self._join(room, "Bob")
                self._run(app_module._handle_start_game(ws, room))
                self.assertIs(self._last_state(ws)["form_game"], wanted)

    def test_the_first_page_learns_which_games_this_server_has(self):
        """Without the file of the forms it must not offer a game that cannot start."""
        with patch("server.app._shared_form_index", return_value=INDEX):
            kinds = self._run(app_module.public_lobby())["kinds"]
        self.assertEqual(kinds, ["classic", "forms", "domino"])
        with patch("server.app._shared_form_index", side_effect=FormIndexUnavailableError("x")):
            self.assertEqual(self._run(app_module.public_lobby())["kinds"], ["classic", "domino"])

    def test_without_the_file_of_the_cases_the_player_reads_why(self):
        app_module.room_manager.rooms.clear()
        ws = _make_ws()
        with patch("server.app._shared_form_index", side_effect=FormIndexUnavailableError("x")):
            with self.assertLogs("server.app", "ERROR"):
                room = self._run(
                    app_module._handle_create_room(ws, {"player_name": "A", "kind": "forms"})
                )
        self.assertIsNone(room)
        self.assertEqual(app_module.room_manager.rooms, {})
        self.assertEqual(self._frames(ws, "error")[0]["message"], app_module._ERR_NO_FORMS)


class TestState(_FormScenario):
    def test_a_classic_state_says_that_it_is_classic(self):
        room, ws = self._start("Alice", "Bob")
        self._run(room.broadcast_game_state())
        state = self._last_state(ws["Alice"])
        self.assertEqual(state["kind"], "classic")
        self.assertEqual((state["supply"], state["form_offers"]), ([], []))
        self.assertEqual(state["form_card"], {})

    def test_everybody_sees_the_supply_and_the_common_card(self):
        room, ws = self._form_game("Alice", "Bob")
        room.game.form_card["kom"] = Claim(1, "majaga")
        self._run(room.broadcast_game_state())
        for name in ("Alice", "Bob"):
            state = self._last_state(ws[name])
            self.assertEqual(state["supply"], ["f", "š", "z", "ž"])
            self.assertEqual(state["form_card"], {"kom": {"player": 1, "word": "MAJAGA"}})

    def test_only_the_player_who_lays_sees_the_offers(self):
        room, ws = self._form_game("Alice", "Bob", racks=["majaga"])
        self._lay(ws["Alice"], room, "majaga")
        offer = {
            "field": "kom",
            "word": "MAJAGA",
            "points": 15,
            "lemmas": [],
        }
        self.assertEqual(self._last_state(ws["Alice"])["form_offers"], [offer])
        self.assertEqual(self._last_state(ws["Bob"])["form_offers"], [])

    def test_a_form_of_two_words_says_which_one_stands_in_the_case(self):
        """A player who meant *väil* must see why the adessive of *väi* is offered."""
        room, ws = self._form_game("Alice", "Bob", words=["väil"], racks=["väil"])
        self._lay(ws["Alice"], room, "väil")
        offers = self._last_state(ws["Alice"])["form_offers"]
        self.assertEqual(
            [(o["field"], o["lemmas"]) for o in offers], [("ad", ["väi"]), ("n", ["väil"])]
        )
        self._send(ws["Alice"], room, action="commit_turn", claim="n")
        self.assertEqual(room.last_move["claim"]["lemmas"], ["väil"])


class TestFormsOfPlayedWords(_FormScenario):
    """Every played word comes with the words that it can be a form of, in both games."""

    def _forms(self, room):
        return {entry["word"]: entry["forms"] for entry in room.last_move["words"]}

    def test_a_move_of_a_classic_game_tells_them(self):
        room, ws = self._start("Alice", "Bob")
        room.game.wordlist.words = {"väil"}
        self._place(room, {(7, 7): "v", (7, 8): "ä", (7, 9): "i", (7, 10): "l"})
        with patch("server.app._shared_form_index", return_value=INDEX):
            self._commit(room, ws["Alice"])
        self.assertEqual(
            self._forms(room),
            {"VÄIL": [{"lemma": "väil", "code": "sg n"}, {"lemma": "väi", "code": "sg ad"}]},
        )
        state = self._last_state(ws["Bob"])
        self.assertEqual(state["move_history"][0]["words"][0]["forms"][1]["lemma"], "väi")

    def test_the_words_of_the_computer_have_them_too(self):
        room, _ws = self._form_game("AI-1", "Alice", words=["toob"], racks=["toob"])
        with (
            patch("server.app.asyncio.sleep", AsyncMock()),
            patch("server.app._maybe_run_ai_turn", AsyncMock()),
            patch("server.app._shared_form_index", return_value=INDEX),
        ):
            self._run(app_module._execute_ai_turn(room))
        self.assertEqual(self._forms(room), {"TOOB": [{"lemma": "tooma", "code": "b"}]})

    def test_nobody_learns_the_forms_of_a_word_before_it_is_played(self):
        room, ws = self._start("Alice", "Bob")
        room.game.wordlist.words = {"väil"}
        self._place(room, {(7, 7): "v", (7, 8): "ä", (7, 9): "i", (7, 10): "l"})
        with patch("server.app._shared_form_index", return_value=INDEX):
            self._run(room.broadcast_game_state())
        self.assertNotIn("väi'", str(self._last_state(ws["Alice"])))

    def test_without_the_file_the_classic_game_goes_on(self):
        room, ws = self._start("Alice", "Bob")
        room.game.wordlist.words = {"väil"}
        self._place(room, {(7, 7): "v", (7, 8): "ä", (7, 9): "i", (7, 10): "l"})
        with patch("server.app._shared_form_index", side_effect=FormIndexUnavailableError("x")):
            self._commit(room, ws["Alice"])
        self.assertEqual(self._forms(room), {"VÄIL": []})


class TestSupplyTile(_FormScenario):
    def test_a_supply_tile_goes_to_the_board_and_back(self):
        room, ws = self._form_game("Alice", "Bob", racks=["okk"])
        self._lay(ws["Alice"], room, "šokk")
        state = self._last_state(ws["Alice"])
        self.assertEqual(state["supply"], ["f", "z", "ž"])
        self.assertEqual([w["word"] for w in state["score_preview"]], ["ŠOKK"])
        self._send(ws["Alice"], room, action="recall_tiles")
        self.assertEqual(self._last_state(ws["Alice"])["supply"], ["f", "š", "z", "ž"])
        self.assertEqual(sorted(room.game.players[0].rack), ["k", "k", "o"])

    def test_a_second_tile_in_one_move_is_refused(self):
        room, ws = self._form_game("Alice", "Bob")
        for col, letter in ((7, "š"), (8, "f")):
            self._send(ws["Alice"], room, action="place_supply_tile", row=7, col=col, letter=letter)
        self.assertEqual(self._frames(ws["Alice"], "error")[0]["message"], app_module._ERR_SUPPLY)
        self.assertIsNone(room.game.board[7][8])

    def test_only_on_your_own_turn_and_only_in_a_form_game(self):
        message = {"action": "place_supply_tile", "row": 7, "col": 7, "letter": "š"}
        room, ws = self._form_game("Alice", "Bob")
        self._send(ws["Bob"], room, **message)
        self.assertEqual(len(self._frames(ws["Bob"], "error")), 1)
        room, ws = self._start("Alice", "Bob")
        self._send(ws["Alice"], room, **message)
        self.assertEqual(len(self._frames(ws["Alice"], "error")), 1)
        self.assertIsNone(room.game.board[7][7])

    def test_a_faulty_letter_is_a_bad_request(self):
        room, ws = self._form_game("Alice", "Bob")
        for letter in (None, 7, "a", ["š"]):
            self._send(ws["Alice"], room, action="place_supply_tile", row=7, col=7, letter=letter)
        self.assertEqual(len(self._frames(ws["Alice"], "error")), 4)
        self.assertEqual(room.game.supply, ["f", "š", "z", "ž"])

    def test_time_that_runs_out_returns_the_tile(self):
        room, ws = self._form_game("Alice", "Bob", racks=["okk"])
        self._lay(ws["Alice"], room, "šokk")
        with patch("server.app._maybe_run_ai_turn", AsyncMock()):
            self._run(app_module._turn_timeout(room, 0, 0))
        self.assertEqual(room.game.supply, ["f", "š", "z", "ž"])
        self.assertEqual(all_tiles(room.game), FULL_SET)


class TestClaim(_FormScenario):
    def _play(self, claim="kom", **names):
        room, ws = self._form_game("Alice", "Bob", racks=["majaga"])
        self._lay(ws["Alice"], room, "majaga")
        message = {"action": "commit_turn"}
        if claim is not None:
            message["claim"] = claim
        self._send(ws["Alice"], room, **message)
        return room, ws

    def test_the_claim_is_a_part_of_the_move(self):
        room, ws = self._play()
        move = room.last_move
        self.assertEqual(
            move["claim"],
            {
                "field": "kom",
                "word": "MAJAGA",
                "points": 15,
                "lemmas": [],
            },
        )
        words = sum(entry["score"] for entry in move["words"])
        self.assertEqual((move["bonus"], move["total_score"]), (0, words + 15))
        self.assertEqual(room.game.players[0].score, words + 15)
        chat = self._frames(ws["Bob"], "chat")[-1]["text"]
        self.assertEqual(chat, f"Alice: MAJAGA: {words} + vormikaart: 15 = {words + 15} p.")

    def test_a_move_without_a_claim_says_so(self):
        room, _ws = self._play(claim=None)
        self.assertIsNone(room.last_move["claim"])
        self.assertEqual(room.game.form_card, {})

    def test_a_case_that_the_word_does_not_have_is_refused_and_the_turn_goes_on(self):
        for claim in ("in", "xyz", 7, ["kom"]):
            room, ws = self._play(claim=claim)
            self.assertEqual(len(self._frames(ws["Alice"], "error")), 1, claim)
            self.assertEqual(len(room.game.current_turn_tiles), 6)
            self.assertEqual(room.move_history, [])

    def test_a_move_taken_back_empties_the_card_and_fills_the_supply(self):
        room, ws = self._form_game("Alice", "Bob", racks=["okk"])
        self._lay(ws["Alice"], room, "šokk")
        self._send(ws["Alice"], room, action="commit_turn", claim="n")
        self.assertEqual(room.game.form_card, {"n": Claim(0, "šokk")})
        self._send(ws["Bob"], room, action="challenge")
        self._send(ws["Alice"], room, action="challenge_accept")
        self.assertEqual(room.game.form_card, {})
        self.assertEqual((room.game.players[0].score, room.game.players[0].card_points), (0, 0))
        self.assertEqual(len(room.game.current_turn_tiles), 4)  # they lie as before the move
        self._send(ws["Alice"], room, action="recall_tiles")
        self.assertEqual(room.game.supply, ["f", "š", "z", "ž"])
        self.assertEqual(all_tiles(room.game), FULL_SET)

    def test_the_result_tells_what_the_card_brought(self):
        room, ws = self._form_game("Alice", "Bob", racks=["majaga", "aa"])
        room.game.tile_bag.clear()
        self._lay(ws["Alice"], room, "majaga")
        self._send(ws["Alice"], room, action="commit_turn", claim="kom")
        scores = self._frames(ws["Bob"], "game_over")[-1]["scores"]
        self.assertEqual([entry["card_points"] for entry in scores], [15, 0])
        self.assertEqual(scores[0]["word_score"], scores[0]["final_score"] - 2)

    def test_a_classic_result_has_no_points_of_a_card(self):
        room, _ws = self._start("Alice", "Bob")
        room.game.apply_end_game_adjustment()
        scores = app_module.serialize_game_over(room.game)["scores"]
        self.assertNotIn("card_points", scores[0])

    def test_a_player_who_returns_finds_the_card_and_the_supply(self):
        room, ws = self._play()
        room.game.supply.remove("š")
        self._leave(room, ws["Alice"])
        again, _room = self._join(room, "Alice")
        state = self._last_state(again)
        self.assertEqual(state["form_card"], {"kom": {"player": 0, "word": "MAJAGA"}})
        self.assertEqual(state["supply"], ["f", "z", "ž"])


class TestComputer(_FormScenario):
    def _computer_moves(self, words, rack):
        room, ws = self._form_game("AI-1", "Alice", words=words, racks=[rack])
        with (
            patch("server.app.asyncio.sleep", AsyncMock()),
            patch("server.app._maybe_run_ai_turn", AsyncMock()),
        ):
            self._run(app_module._execute_ai_turn(room))
        return room, ws

    def test_it_claims_a_case(self):
        room, _ws = self._computer_moves(["majaga"], "majagao")
        self.assertEqual(room.last_move["claim"]["field"], "kom")
        self.assertEqual(room.game.form_card, {"kom": Claim(0, "majaga")})
        self.assertEqual(room.game.players[0].score, room.last_move["total_score"])

    def test_it_uses_the_supply(self):
        room, _ws = self._computer_moves(["šokk"], "okk")
        self.assertEqual(room.last_move["words"][0]["word"], "ŠOKK")
        self.assertEqual(room.game.supply, ["f", "z", "ž"])
        self.assertEqual(all_tiles(room.game), FULL_SET)

    def test_a_challenged_move_of_it_returns_everything(self):
        room, ws = self._computer_moves(["šokk"], "okk")
        self._send(ws["Alice"], room, action="challenge")
        self.assertEqual(room.game.supply, ["f", "š", "z", "ž"])
        self.assertEqual(room.game.form_card, {})
        self.assertEqual(all_tiles(room.game), FULL_SET)

    def test_a_hint_can_use_the_supply(self):
        room, ws = self._form_game("Alice", "Bob", racks=["okk"], words=["šokk"])
        self._send(ws["Alice"], room, action="hint")
        state = self._last_state(ws["Alice"])
        self.assertEqual([w["word"] for w in state["score_preview"]], ["ŠOKK"])
        self.assertEqual(state["supply"], ["f", "z", "ž"])
        self.assertEqual([o["field"] for o in state["form_offers"]], ["n"])


class TestNumbersOfThePage(unittest.TestCase):
    """The page draws the card by itself, so its numbers must be those of the game."""

    def test_the_cards_of_the_page_have_the_fields_and_points_of_the_game(self):
        import json
        import re
        from pathlib import Path

        script = (Path(__file__).parent.parent / "web" / "js" / "constants.js").read_text("utf-8")
        fields = []
        for name in ("CASE_PARTS", "VERB_PARTS"):
            text = re.search(rf"export const {name} = (\[.*?\n\]);", script, re.S).group(1)
            text = re.sub(r"(?<=[{,\s])([a-z]+):", r'"\1":', re.sub(r",(\s*[\]}])", r"\1", text))
            fields += [entry for part in json.loads(text) for entry in part]
        self.assertEqual([entry["field"] for entry in fields], list(FIELDS))
        self.assertEqual({entry["field"]: entry["points"] for entry in fields}, FIELD_POINTS)
        labels = [entry["label"] for entry in fields]
        self.assertEqual(len(set(labels)), len(labels))


if __name__ == "__main__":
    unittest.main()
