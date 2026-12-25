import unittest
from typing import List, Optional

from game.word_validator import Refusal, WordValidator


class MockWordList:
    """A simple mock wordlist for testing."""

    def __init__(self, words):
        self.words = set(words)

    def is_valid_word(self, word: str) -> bool:
        return word.lower() in self.words


class TestWordValidator(unittest.TestCase):
    def setUp(self):
        # Create a mock wordlist for testing
        test_words = {"ema", "maa", "kes", "sees", "ses", "emas", "ems", "ms"}
        self.wordlist = MockWordList(test_words)
        self.validator = WordValidator(self.wordlist)

    def create_empty_board(self) -> List[List[Optional[str]]]:
        return [[None for _ in range(15)] for _ in range(15)]

    def test_disconnected_tile_placement(self):
        """Test that disconnected tile placements are marked as invalid."""
        board = [[None] * 15 for _ in range(15)]
        tiles = {(7, 7), (10, 10)}  # Disconnected tiles
        self.assertFalse(self.validator._are_turn_tiles_connected(board, tiles))

    def test_continuous_line_validation(self):
        """Test that tiles must form a continuous line."""
        board = [[None] * 15 for _ in range(15)]

        # Test horizontal placement
        tiles = {(7, 7), (7, 8), (7, 9)}  # Continuous line
        self.assertTrue(self.validator._are_turn_tiles_connected(board, tiles))

        tiles = {(7, 7), (7, 9)}  # Gap in line
        self.assertFalse(self.validator._are_turn_tiles_connected(board, tiles))

        # Test vertical placement
        tiles = {(7, 7), (8, 7), (9, 7)}  # Continuous line
        self.assertTrue(self.validator._are_turn_tiles_connected(board, tiles))

        tiles = {(7, 7), (9, 7)}  # Gap in line
        self.assertFalse(self.validator._are_turn_tiles_connected(board, tiles))

    def test_tiles_must_be_adjacent(self):
        """Test that tiles must be adjacent to each other in a continuous line."""
        board = [[None] * 15 for _ in range(15)]

        # Test with gaps
        tiles = {(7, 7), (7, 9)}  # Horizontal gap
        self.assertFalse(self.validator._are_turn_tiles_connected(board, tiles))

        tiles = {(7, 7), (9, 7)}  # Vertical gap
        self.assertFalse(self.validator._are_turn_tiles_connected(board, tiles))

    def test_placement_through_existing_tiles(self):
        """Test that placement through existing tiles is valid."""
        board = [[None] * 15 for _ in range(15)]
        # Place an existing tile
        board[8][7] = "U"

        # Test vertical placement through existing tile
        tiles = {(7, 7), (9, 7)}  # K and S around existing U
        self.assertTrue(self.validator._are_turn_tiles_connected(board, tiles))

        # Test horizontal placement through existing tile
        board = [[None] * 15 for _ in range(15)]
        board[7][8] = "U"
        tiles = {(7, 7), (7, 9)}  # K and S around existing U
        self.assertTrue(self.validator._are_turn_tiles_connected(board, tiles))


class TestRefusal(unittest.TestCase):
    """Why a placement is not allowed, so that the player can be told."""

    WORDS = {"ema", "te", "om", "emad"}

    def setUp(self):
        self.validator = WordValidator(MockWordList(self.WORDS))
        self.board = [[None] * 15 for _ in range(15)]

    def _place(self, letters, first_move=False):
        """Put {(row, col): letter} on the board as this turn's tiles and validate."""
        for (row, col), letter in letters.items():
            self.board[row][col] = letter
        self.validator.validate_placement(self.board, set(letters), first_move)
        return self.validator.refusal

    def _existing(self, word, row, col):
        for i, letter in enumerate(word):
            self.board[row][col + i] = letter

    def test_valid_word_is_not_refused(self):
        self.assertIsNone(self._place({(7, 7): "e", (7, 8): "m", (7, 9): "a"}, first_move=True))
        self.assertTrue(self.validator.is_placement_valid())

    def test_no_tiles_are_not_refused(self):
        self.assertIsNone(self._place({}, first_move=True))

    def test_tiles_in_two_rows_and_columns(self):
        self.assertEqual(
            self._place({(7, 7): "e", (8, 8): "m"}, first_move=True), Refusal.NOT_IN_LINE
        )

    def test_empty_square_between_the_tiles(self):
        self.assertEqual(self._place({(7, 7): "e", (7, 9): "a"}, first_move=True), Refusal.GAP)

    def test_first_move_beside_the_centre(self):
        tiles = {(6, 7): "e", (6, 8): "m", (6, 9): "a"}
        self.assertEqual(self._place(tiles, first_move=True), Refusal.OFF_CENTRE)

    def test_later_move_that_touches_nothing(self):
        self._existing("ema", 7, 7)
        self.assertEqual(self._place({(0, 0): "o", (0, 1): "m"}), Refusal.APART)

    def test_single_tile_on_an_empty_board(self):
        self.assertEqual(self._place({(7, 7): "e"}, first_move=True), Refusal.SINGLE_TILE)

    def test_unknown_words_are_named_once_in_reading_order(self):
        self._existing("ema", 7, 7)
        self.assertEqual(self._place({(6, 7): "k", (6, 8): "s"}), Refusal.UNKNOWN_WORDS)
        self.assertEqual(self.validator.unknown_words, ["ks", "ke", "sm"])

    def test_word_formed_in_two_places_is_named_once(self):
        self._existing("sas", 7, 7)
        self._place({(6, 7): "k", (6, 8): "o", (6, 9): "k"})
        self.assertEqual(self.validator.unknown_words, ["kok", "ks", "oa"])

    def test_known_words_are_not_named(self):
        self._existing("ema", 7, 7)
        self.assertEqual(self._place({(7, 10): "d", (8, 10): "s"}), Refusal.UNKNOWN_WORDS)
        self.assertEqual(self.validator.unknown_words, ["ds"])

    def test_unknown_word_whose_every_letter_crosses_a_known_word(self):
        """ "to" is no word, although t+e and o+m downwards are."""
        self._existing("ema", 7, 7)
        self.assertEqual(self._place({(6, 7): "t", (6, 8): "o"}), Refusal.UNKNOWN_WORDS)
        self.assertEqual(self.validator.unknown_words, ["to"])
        self.assertFalse(self.validator.word_validity[(6, 7)])
        self.assertFalse(self.validator.is_placement_valid())

    def test_next_placement_forgets_the_refusal(self):
        self._place({(7, 7): "e", (7, 9): "a"}, first_move=True)
        self.assertIsNone(self._place({(7, 7): "e", (7, 8): "m", (7, 9): "a"}, first_move=True))
        self.assertEqual(self.validator.unknown_words, [])


if __name__ == "__main__":
    unittest.main()
