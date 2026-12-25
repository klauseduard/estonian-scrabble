import logging
from enum import Enum
from typing import Dict, List, Optional, Set, Tuple

from wordlist import WordList


class Refusal(Enum):
    """Why a placement is not allowed. The values are part of the server's protocol."""

    NOT_IN_LINE = "line"
    GAP = "gap"
    OFF_CENTRE = "centre"
    APART = "apart"
    SINGLE_TILE = "single"
    UNKNOWN_WORDS = "words"


class WordValidator:
    def __init__(self, wordlist: WordList):
        self.wordlist = wordlist
        self.word_validity: Dict[Tuple[int, int], bool] = {}
        # What the last validate_placement() found wrong, for the player to read
        self.refusal: Optional[Refusal] = None
        self.unknown_words: List[str] = []
        self.logger = logging.getLogger(__name__)

    def get_word_at_position(
        self, board: List[List[Optional[str]]], row: int, col: int
    ) -> List[Tuple[str, List[Tuple[int, int]]]]:
        """Get horizontal and vertical words at the given position."""
        words = []
        directions = [(0, 1), (1, 0)]  # Horizontal and vertical

        for dy, dx in directions:
            # Find word start
            start_row, start_col = row, col
            while (
                start_row - dy >= 0
                and start_col - dx >= 0
                and board[start_row - dy][start_col - dx] is not None
            ):
                start_row -= dy
                start_col -= dx

            # Build word
            word = ""
            positions = []
            curr_row, curr_col = start_row, start_col
            while (
                curr_row < len(board)
                and curr_col < len(board[0])
                and board[curr_row][curr_col] is not None
            ):
                word += board[curr_row][curr_col]
                positions.append((curr_row, curr_col))
                curr_row += dy
                curr_col += dx

            if len(word) > 1:
                self.logger.debug(f"Found word: '{word}' at positions {positions}")
                words.append((word, positions))

        return words

    def _is_connected_to_existing(
        self,
        board: List[List[Optional[str]]],
        current_turn_tiles: Set[Tuple[int, int]],
        first_move: bool = False,
    ) -> bool:
        """Check if new tiles are connected to existing tiles on the board."""
        center = len(board) // 2

        if first_move:
            # For first move, check if any tile is on center
            return (center, center) in current_turn_tiles

        # For subsequent moves, check if any new tile is adjacent to an existing tile
        for row, col in current_turn_tiles:
            # Check all adjacent positions
            for dr, dc in [(0, 1), (1, 0), (0, -1), (-1, 0)]:
                new_row, new_col = row + dr, col + dc
                if (
                    0 <= new_row < len(board)
                    and 0 <= new_col < len(board[0])
                    and board[new_row][new_col] is not None
                    and (new_row, new_col) not in current_turn_tiles
                ):
                    return True
        return False

    def _are_turn_tiles_connected(
        self, board: List[List[Optional[str]]], current_turn_tiles: Set[Tuple[int, int]]
    ) -> bool:
        """Check if all tiles placed in current turn form a continuous line."""
        if not current_turn_tiles:
            return True
        if len(current_turn_tiles) == 1:
            return True

        # Find if tiles form a line (horizontal or vertical)
        tiles = list(current_turn_tiles)
        rows = [r for r, _ in tiles]
        cols = [c for _, c in tiles]

        # Check if tiles are in same row
        if len(set(rows)) == 1:
            # All tiles in same row - check if continuous
            cols = sorted(cols)
            # Each position between min and max col needs a current-turn or existing tile
            return all(
                (rows[0], col) in current_turn_tiles
                or (board[rows[0]][col] is not None and (rows[0], col) not in current_turn_tiles)
                for col in range(cols[0], cols[-1] + 1)
            )

        # Check if tiles are in same column
        if len(set(cols)) == 1:
            # All tiles in same column - check if continuous
            rows = sorted(rows)
            # Each position between min and max row needs a current-turn or existing tile
            return all(
                (row, cols[0]) in current_turn_tiles
                or (board[row][cols[0]] is not None and (row, cols[0]) not in current_turn_tiles)
                for row in range(rows[0], rows[-1] + 1)
            )

        # Tiles neither in same row nor column
        return False

    def structure_refusal(
        self,
        board: List[List[Optional[str]]],
        current_turn_tiles: Set[Tuple[int, int]],
        first_move: bool = False,
    ) -> Optional[Refusal]:
        """What is wrong with where the tiles lie, whatever the words are."""
        rows = {row for row, _ in current_turn_tiles}
        cols = {col for _, col in current_turn_tiles}
        if len(rows) > 1 and len(cols) > 1:
            return Refusal.NOT_IN_LINE
        if not self._are_turn_tiles_connected(board, current_turn_tiles):
            return Refusal.GAP
        if not self._is_connected_to_existing(board, current_turn_tiles, first_move):
            return Refusal.OFF_CENTRE if first_move else Refusal.APART
        if not self.words_of_turn(board, current_turn_tiles):
            return Refusal.SINGLE_TILE
        return None

    def words_of_turn(
        self, board: List[List[Optional[str]]], current_turn_tiles: Set[Tuple[int, int]]
    ) -> List[Tuple[str, List[Tuple[int, int]]]]:
        """Every word that this turn's tiles form, once each, with its positions."""
        words = {}
        for row, col in sorted(current_turn_tiles):
            for word, positions in self.get_word_at_position(board, row, col):
                words.setdefault(tuple(positions), (word, positions))
        return list(words.values())

    def validate_placement(
        self,
        board: List[List[Optional[str]]],
        current_turn_tiles: Set[Tuple[int, int]],
        first_move: bool = False,
    ) -> Dict[Tuple[int, int], bool]:
        """Validate all words formed by the current turn's tiles.

        Returns whether each position is part of valid words only. ``refusal``
        and ``unknown_words`` then say what is wrong, if anything is.
        """
        self.word_validity.clear()
        self.unknown_words = []
        self.refusal = None
        if not current_turn_tiles:
            return self.word_validity

        self.refusal = self.structure_refusal(board, current_turn_tiles, first_move)
        if self.refusal is not None:
            self.word_validity.update((pos, False) for pos in current_turn_tiles)
            return self.word_validity

        for word, positions in self.words_of_turn(board, current_turn_tiles):
            is_valid = self.wordlist.is_valid_word(word)
            if not is_valid and word not in self.unknown_words:
                self.unknown_words.append(word)
            for pos in positions:
                # A tile in a valid word may cross an invalid one, and then it
                # stays invalid whichever of the two is looked up last.
                self.word_validity[pos] = is_valid and self.word_validity.get(pos, True)
        if self.unknown_words:
            self.refusal = Refusal.UNKNOWN_WORDS
        return self.word_validity

    def is_placement_valid(self) -> bool:
        """Check if all words in current placement are valid."""
        return self.refusal is None
