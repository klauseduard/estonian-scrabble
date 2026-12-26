"""Tests for Doomino on the server: the pairs in a move, the exchange, the computer."""

import unittest
from collections import Counter
from unittest.mock import AsyncMock, patch

from game.domino import LYING, RACK, STANDING, sort_of
from server import app as app_module
from tests.test_domino import (
    FULL_SET,
    RACK_OF_MAJAS,
    domino_game,
    sorts,
    tiles_in_play,
)
from tests.test_form_game import AnyWord, OnlyWords
from tests.test_server import _RoomScenario

WORDS = ("majas", "maja", "ma", "jas", "as")


class _DominoScenario(_RoomScenario):
    def _domino_game(self, *names, rack=RACK_OF_MAJAS, words=WORDS, **create_payload):
        """A started game; the first player has this rack."""
        room, ws = self._start(*names, kind="domino", **create_payload)
        wordlist = OnlyWords(*words)
        wordlist.strict = wordlist
        room.game = domino_game(rack, wordlist=wordlist, num_players=len(names))
        for player, name in zip(room.game.players, names):
            player.name = name
        return room, ws

    def _send(self, ws, room, **message):
        with patch("server.app._maybe_run_ai_turn", AsyncMock()):
            self._run(app_module._dispatch(ws, room, message))

    def _lay(self, ws, room, *tiles):
        for tile, row, col in tiles:
            idx = room.game.current_player.rack.index(tile)
            self._send(ws, room, action="place_tile", row=row, col=col, tile_idx=idx)

    def _lay_majas(self, ws, room):
        self._lay(ws, room, ("-ma", 7, 6), ("j", 7, 8), ("-as", 7, 9))


class TestPairs(_DominoScenario):
    def test_the_state_names_the_game(self):
        room, ws = self._domino_game("Alice", "Bob")
        self._run(room.broadcast_game_state())
        state = self._last_state(ws["Alice"])
        self.assertEqual((state["kind"], state["supply"]), ("domino", []))

    def test_the_bag_counts_letters(self):
        room, ws = self._domino_game("Alice", "Bob")
        room.game.tile_bag = ["-st", "|is", "a"]
        self._run(room.broadcast_game_state())
        self.assertEqual(self._last_state(ws["Alice"])["tiles_remaining"], 5)

    def test_only_the_player_sees_the_pairs_of_the_turn(self):
        room, ws = self._domino_game("Alice", "Bob")
        self._lay_majas(ws["Alice"], room)
        own, other = (self._last_state(ws[name]) for name in ("Alice", "Bob"))
        ma = {"text": "ma", "row": 7, "col": 6, "down": False}
        self.assertEqual(own["current_pairs"], [ma, {**ma, "text": "as", "col": 9}])
        self.assertEqual((other["current_pairs"], other["laid_pairs"]), ([], []))
        self.assertEqual([word["word"] for word in own["score_preview"]], ["MAJAS"])
        self._send(ws["Alice"], room, action="commit_turn")
        self.assertEqual(self._last_state(ws["Bob"])["laid_pairs"], own["current_pairs"])

    def test_a_tap_takes_one_pair_back_and_the_button_all_tiles(self):
        room, ws = self._domino_game("Alice", "Bob")
        self._lay_majas(ws["Alice"], room)
        self._send(ws["Alice"], room, action="remove_tile", row=7, col=10)
        self.assertEqual(len(self._last_state(ws["Alice"])["current_turn_tiles"]), 3)
        self._send(ws["Alice"], room, action="recall_tiles")
        self.assertEqual(sorted(room.game.players[0].rack), sorted(RACK_OF_MAJAS))
        self.assertEqual(self._last_state(ws["Alice"])["current_pairs"], [])

    def test_the_player_reads_why_a_pair_does_not_fit(self):
        room, ws = self._domino_game("Alice", "Bob")
        self._lay(ws["Alice"], room, ("-ma", 7, 14))
        self._lay(ws["Alice"], room, ("j", 7, 7), ("-ma", 7, 6), ("a", 7, 7))
        errors = [frame["message"] for frame in self._frames(ws["Alice"], "error")]
        no_room, taken = app_module._ERR_PAIR_ROOM, app_module._ERR_SQUARE_TAKEN
        self.assertEqual(errors, [no_room, no_room, taken])

    def test_a_standing_pair_in_a_lying_word_is_refused(self):
        room, ws = self._domino_game("Alice", "Bob")
        self._lay(ws["Alice"], room, ("|st", 7, 7), ("a", 7, 8))
        self._send(ws["Alice"], room, action="commit_turn")
        self.assertEqual(self._frames(ws["Alice"], "move_refused")[-1]["reason"], "line")


class TestMove(_DominoScenario):
    def test_a_move_taken_back_restores_the_pairs(self):
        room, ws = self._domino_game("Alice", "Bob", rack=())
        room.game.word_validator.wordlist = AnyWord()
        rack = sorted(room.game.players[0].rack)
        pair = next(tile for tile in rack if sort_of(tile) == LYING)
        single = next(tile for tile in rack if tile.isalpha())
        self._lay(ws["Alice"], room, (pair, 7, 6), (single, 7, 8))
        self._send(ws["Alice"], room, action="commit_turn")
        self.assertEqual(len(room.game.laid_pairs), 1)
        self._send(ws["Bob"], room, action="challenge")
        self._send(ws["Alice"], room, action="challenge_accept")
        self.assertEqual((len(room.game.current_pairs), room.game.laid_pairs), (1, []))
        self._send(ws["Alice"], room, action="recall_tiles")
        self.assertEqual(sorted(room.game.players[0].rack), rack)
        self.assertEqual(tiles_in_play(room.game), FULL_SET)

    def test_after_the_next_move_the_rack_is_full_again(self):
        room, ws = self._domino_game("Alice", "Bob")
        self._lay_majas(ws["Alice"], room)
        self._send(ws["Alice"], room, action="commit_turn")
        self.assertEqual(len(room.game.players[0].rack), 6)
        self._send(ws["Bob"], room, action="pass_turn")
        self.assertEqual(sorts(room.game.players[0].rack), Counter(RACK))

    def test_a_refused_action_leaves_the_right_to_challenge(self):
        """It is still Bob's turn, and he has not accepted Alice's move by it."""
        for action in ("place_tile", "exchange_tiles"):
            room, ws = self._domino_game("Alice", "Bob")
            game = room.game
            self._lay_majas(ws["Alice"], room)
            self._send(ws["Alice"], room, action="commit_turn")
            game.players[1].rack = ["-ma", "a"]
            if action == "place_tile":  # the second letter would leave the board
                message = {"row": 7, "col": 14, "tile_idx": 0}
            else:
                game.tile_bag = [t for t in game.tile_bag if sort_of(t) != LYING]
                message = {"tile_indices": [0]}
            self._send(ws["Bob"], room, action=action, **message)
            self.assertEqual(len(self._frames(ws["Bob"], "error")), 1)
            self.assertEqual(len(game.players[0].rack), 6)  # Alice still waits for her tiles
            self._send(ws["Bob"], room, action="challenge")
            self.assertEqual(len(self._frames(ws["Bob"], "error")), 1, action)

    def test_an_exchange_leaves_the_opponent_the_tiles_of_the_last_move(self):
        """Alice draws first, so the only lying pairs in the bag are hers."""
        room, ws = self._domino_game("Alice", "Bob")
        game = room.game
        self._lay_majas(ws["Alice"], room)
        self._send(ws["Alice"], room, action="commit_turn")
        game.players[1].rack = ["-ma", "a"]
        game.tile_bag = [t for t in game.tile_bag if sort_of(t) != LYING] + ["-st", "-is"]
        self._send(ws["Bob"], room, action="exchange_tiles", tile_indices=[0])
        self.assertEqual(len(self._frames(ws["Bob"], "error")), 1)
        self.assertEqual(game.players[1].rack, ["-ma", "a"])

    def test_time_that_runs_out_returns_the_pairs(self):
        room, ws = self._domino_game("Alice", "Bob")
        self._lay_majas(ws["Alice"], room)
        with patch("server.app._maybe_run_ai_turn", AsyncMock()):
            self._run(app_module._turn_timeout(room, 0, 0))
        self.assertEqual(sorted(room.game.players[0].rack), sorted(RACK_OF_MAJAS))

    def test_the_whole_rack_of_nine_tiles_can_be_exchanged(self):
        room, ws = self._domino_game("Alice", "Bob", rack=())
        self._send(ws["Alice"], room, action="exchange_tiles", tile_indices=list(range(9)))
        self.assertEqual(self._frames(ws["Alice"], "error"), [])
        self.assertEqual(room.move_history[-1]["tile_count"], 9)
        self.assertEqual(sorts(room.game.players[0].rack), Counter(RACK))
        self.assertEqual(tiles_in_play(room.game), FULL_SET)

    def test_the_classic_game_still_takes_seven_at_most(self):
        room, ws = self._start("Alice", "Bob")
        self._send(ws["Alice"], room, action="exchange_tiles", tile_indices=list(range(8)))
        self.assertEqual(len(self._frames(ws["Alice"], "error")), 1)

    def test_an_exchange_without_enough_of_a_sort_is_refused(self):
        room, ws = self._domino_game("Alice", "Bob")
        room.game.tile_bag = [t for t in room.game.tile_bag if sort_of(t) != STANDING]
        self._send(ws["Alice"], room, action="exchange_tiles", tile_indices=[2])
        messages = [frame["message"] for frame in self._frames(ws["Alice"], "error")]
        self.assertEqual(messages, [app_module._ERR_BAG_LACKS_SORT])


class TestComputer(_DominoScenario):
    def test_it_lays_pairs_and_a_challenge_returns_them(self):
        room, ws = self._domino_game("AI-1", "Alice", words=("majas",))
        with (
            patch("server.app.asyncio.sleep", AsyncMock()),
            patch("server.app._maybe_run_ai_turn", AsyncMock()),
        ):
            self._run(app_module._execute_ai_turn(room))
        self.assertEqual(room.last_move["words"][0]["word"], "MAJAS")
        self.assertGreater(len(room.game.laid_pairs), 0)
        self._send(ws["Alice"], room, action="challenge")
        self.assertEqual((room.game.laid_pairs, room.game.current_pairs), ([], []))
        self.assertEqual(sorted(room.game.players[0].rack), sorted(RACK_OF_MAJAS))

    def test_a_hint_can_lay_pairs(self):
        room, ws = self._domino_game("Alice", "Bob", words=("majas",))
        self._send(ws["Alice"], room, action="hint")
        state = self._last_state(ws["Alice"])
        self.assertEqual([word["word"] for word in state["score_preview"]], ["MAJAS"])


if __name__ == "__main__":
    unittest.main()
