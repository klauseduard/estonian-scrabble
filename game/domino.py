"""Doomino: a game with tiles that hold a pair of letters, beside the single ones.

A pair has a fixed direction: one that lies reads from left to right, and one
that stands reads from top to bottom. The pairs are the most frequent ones in
Estonian words. With pairs chosen at random, half of the tiles stayed on the
racks in simulated games.

On a rack and in the bag, a tile is a string: "a" or "_" for a single tile, and
"-st" or "|st" for a pair that lies or stands.
"""

import random
from typing import Dict, List, NamedTuple, Tuple

from .constants import LETTER_DISTRIBUTION
from .form_card import FOREIGN_LETTERS

LYING = "-"
STANDING = "|"

# A rack holds so many tiles of each sort, and a tile that was played is replaced
# by one of its sort. With three single tiles, 13% of the turns had no move; with
# five it is 6%, as in the classic game.
RACK: Dict[str, int] = {LYING: 2, STANDING: 2, "": 5}

# The most frequent pairs of neighbours in the words of two to eight letters
# (forms of the generated list that occur in the Estonian Wikipedia), one tile
# each. They take at most 70% of the tiles of a letter: else no single A, I, S,
# T or L would be left.
PAIRS = (
    *("st", "is", "se", "as", "id", "ta", "us", "al", "va", "si", "ma", "te"),
    *("el", "le", "de", "ka", "at", "li", "ri", "tu", "in", "ku", "ud", "oo"),
)

# A move with so many letters brings the 50 points of a whole rack. The rack of
# this game holds 13, and with seven the bonus came four times as often as in
# the classic game.
BONUS_LETTERS = 8


class Pair(NamedTuple):
    """A pair on the board, by the square of its first letter."""

    text: str
    row: int
    col: int
    down: bool

    @property
    def squares(self) -> List[Tuple[int, int]]:
        second = (self.row + 1, self.col) if self.down else (self.row, self.col + 1)
        return [(self.row, self.col), second]

    @property
    def tile(self) -> str:
        return (STANDING if self.down else LYING) + self.text


def sort_of(tile: str) -> str:
    """LYING or STANDING for a pair, and "" for a single tile."""
    return tile[0] if len(tile) > 1 else ""


def letters_of(tile: str) -> str:
    return tile[1:] if len(tile) > 1 else tile


def new_bag() -> List[str]:
    """The tiles of a game, shuffled: chance decides which half of the pairs lies.

    Pairs and single tiles together hold the letters of the classic game, but
    without F, Š, Z and Ž, which are hard to place with fewer single tiles.
    """
    pairs = random.sample(PAIRS, len(PAIRS))
    half = len(pairs) // 2
    tiles = [LYING + text for text in pairs[:half]] + [STANDING + text for text in pairs[half:]]
    in_pairs = "".join(PAIRS)
    for letter, info in LETTER_DISTRIBUTION.items():
        if letter not in FOREIGN_LETTERS:
            tiles.extend([letter] * (info["count"] - in_pairs.count(letter)))
    random.shuffle(tiles)
    return tiles
