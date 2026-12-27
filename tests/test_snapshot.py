"""A move that is taken back leaves no trace in the state of the game."""

import copy
import unittest

from game.state import GameState
from tests.test_form_game import CASES, AnyWord


def _games():
    """A new game of each kind."""
    kinds = ({}, {"form_index": CASES}, {"domino": True})
    return [GameState(num_players=3, wordlist=AnyWord(), **options) for options in kinds]


def _content(game):
    """Everything that the game remembers, apart from the words of the language."""
    shared = ("wordlist", "word_validator", "form_index")
    return copy.deepcopy({name: vars(game)[name] for name in vars(game) if name not in shared})


class TestSnapshot(unittest.TestCase):
    def _play(self, game, settle=False):
        """The first move of the game, with a blank in it."""
        rack = game.current_player.rack
        rack[:3] = ["_", "a", "-st"] if game.kind == "domino" else ["_", "a", "s"]
        before = _content(game), game.snapshot()
        game.place_tile(7, 6, 0, designated_letter="k")
        game.place_tile(7, 7, 0)
        game.place_tile(7, 8, 0)
        self.assertTrue(game.commit_turn(settle=settle))
        return before

    def test_a_move_with_a_blank_is_undone_completely(self):
        for game in _games():
            with self.subTest(kind=game.kind):
                before, snapshot = self._play(game)
                self.assertNotEqual(_content(game), before)
                game.restore(snapshot)
                self.assertEqual(_content(game), before)

    def test_the_end_of_the_game_is_undone_too(self):
        for game in _games():
            with self.subTest(kind=game.kind):
                game.tile_bag.clear()
                del game.current_player.rack[3:]
                before, snapshot = self._play(game, settle=True)
                self.assertTrue(game.game_over)
                self.assertTrue(game.end_game_details)
                game.restore(snapshot)
                self.assertEqual(_content(game), before)

    def test_passes_are_counted_as_before(self):
        for game in _games():
            with self.subTest(kind=game.kind):
                game.next_player()
                before, snapshot = _content(game), game.snapshot()
                game.next_player()
                game.restore(snapshot)
                self.assertEqual(_content(game), before)

    def test_what_happens_after_the_restore_does_not_reach_the_snapshot(self):
        for game in _games():
            with self.subTest(kind=game.kind):
                before, snapshot = self._play(game)
                game.restore(snapshot)
                game.players[0].rack.clear()
                game.board[0][0] = "x"
                game.restore(snapshot)
                self.assertEqual(_content(game), before)

    def test_a_field_that_a_later_version_adds_is_undone_without_further_work(self):
        for game in _games():
            with self.subTest(kind=game.kind):
                game.new_rule = {"claimed": []}
                snapshot = game.snapshot()
                game.new_rule["claimed"].append(1)
                game.restore(snapshot)
                self.assertEqual(game.new_rule, {"claimed": []})

    def test_the_words_of_the_language_are_not_copied(self):
        for game in _games():
            with self.subTest(kind=game.kind):
                shared = game.wordlist, game.word_validator, game.form_index
                game.restore(game.snapshot())
                for old, new in zip(shared, (game.wordlist, game.word_validator, game.form_index)):
                    self.assertIs(old, new)


if __name__ == "__main__":
    unittest.main()
