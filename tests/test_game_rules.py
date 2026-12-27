"""docs/game_rules.md tells the numbers of the code."""

import inspect
import re
import unittest
from collections import Counter
from pathlib import Path

from game.constants import ALL_TILES_BONUS, LETTER_DISTRIBUTION, RACK_SIZE
from game.domino import BONUS_LETTERS, LYING, PAIRS, RACK, STANDING, letters_of, new_bag
from game.form_card import FIELD_POINTS, FOREIGN_LETTERS
from game.state import GameState

_PAGE = (Path(__file__).parent.parent / "docs" / "game_rules.md").read_text(encoding="utf-8")


def _rows(heading: str):
    """The cells of the first table after this heading, without its two first lines."""
    lines = _PAGE.split(heading, 1)[1].splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("|"))
    for line in lines[start + 2 :]:
        if not line.startswith("|"):
            return
        yield [cell.strip() for cell in line.strip("|").split("|")]


class TestGameRules(unittest.TestCase):
    def test_letters(self):
        told = {
            "_" if letter == "blank" else letter: {"count": int(count), "points": int(points)}
            for letter, count, points in _rows("### Letters")
        }
        self.assertEqual(told, LETTER_DISTRIBUTION)

    def test_what_the_games_differ_in(self):
        numbers = {
            row[0]: [re.findall(r"\d+", cell) for cell in row[1:]] for row in _rows("# Rules")
        }
        tiles = sum(letter["count"] for letter in LETTER_DISTRIBUTION.values())
        beside = sum(LETTER_DISTRIBUTION[letter]["count"] for letter in FOREIGN_LETTERS)
        bag = new_bag()
        letters = sum(len(letters_of(tile)) for tile in bag)
        on_rack = sum(count * (2 if sort else 1) for sort, count in RACK.items())
        self.assertEqual(
            numbers["Tiles in the bag"],
            [[str(tiles)], [str(tiles - beside)], [str(len(bag)), str(letters)]],
        )
        self.assertEqual(
            numbers["Tiles on a rack"],
            [[str(RACK_SIZE)], [str(RACK_SIZE)], [str(sum(RACK.values())), str(on_rack)]],
        )
        self.assertEqual(
            numbers[f"{ALL_TILES_BONUS} extra points for"],
            [[str(RACK_SIZE)], [str(RACK_SIZE)], [str(BONUS_LETTERS)]],
        )

    def test_forms(self):
        cases = {
            "n",
            "g",
            "p",
            "ill",
            "in",
            "ad",
            "el",
            "all",
            "abl",
            "tr",
            "ter",
            "es",
            "ab",
            "kom",
        }
        counts = Counter((points, field in cases) for field, points in FIELD_POINTS.items())
        words = {"other eight": 8}
        for points, nouns, verbs in _rows("**Forms bring points.**"):
            for cell, is_case in ((nouns, True), (verbs, False)):
                told = words.get(cell.removeprefix("the "))
                if told is None:
                    cell = cell.replace("first, second and third person singular", "1sg, 2sg, 3sg")
                    told = len(cell.split(", "))
                self.assertEqual(told, counts[int(points), is_case], (points, cell))

    def test_numbers_in_the_text(self):
        size = inspect.signature(GameState).parameters["board_size"].default
        for text in (
            f"{size} × {size} squares",
            f"The bag has {len(PAIRS)} pairs",
            f"{RACK[LYING]} lying pairs, {RACK[STANDING]} standing pairs and {RACK['']} single",
        ):
            self.assertIn(text, _PAGE)


if __name__ == "__main__":
    unittest.main()
