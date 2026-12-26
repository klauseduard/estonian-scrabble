"""The rules that make a case game out of Scrabble: the numbers and the offers.

Two things differ from the classic game. The four letters that almost only
loanwords have lie beside the board, and anybody may use one of them in a move
as if it were on the rack. And there is a card with the fourteen cases, common to
all players: after a move, one case of the words that it formed can be claimed
for points. Each case can be claimed once in a game, by whoever comes first.

GameState keeps the supply and the card. This module says what a claim is
worth, for the state and for the computer that chooses a move.
"""

from dataclasses import dataclass
from typing import Container, Iterable, List, NamedTuple

from .forms import CASES, FormIndex

# In the order in which they lie beside the board
FOREIGN_LETTERS = ("f", "š", "z", "ž")

# By how hard a case is on the board, not by how often people use it: -ga needs
# one of the two G tiles, so the comitative is the hardest of all
_EASY, _MEDIUM, _HARD = 5, 10, 15
CASE_POINTS = {
    **dict.fromkeys(("n", "g", "p"), _EASY),
    **dict.fromkeys(("ill", "in", "ad"), _MEDIUM),
    **dict.fromkeys(("el", "all", "abl", "tr", "ter", "es", "ab", "kom"), _HARD),
}


class Claim(NamedTuple):
    """Who has claimed a case, and with which word."""

    player: int  # the index of the player
    word: str


@dataclass(frozen=True)
class Offer:
    """A case that a player can claim for the move on the board."""

    case: str
    word: str
    points: int


def offers_for(words: Iterable[str], taken: Container[str], index: FormIndex) -> List[Offer]:
    """What can be claimed for a move that formed *words*, the best first.

    *taken* are the cases that somebody has claimed already. A case that
    several of the words show is offered once, for the first of them.
    """
    found = {}
    for word in words:
        for case in index.cases_of(word):
            if case not in taken:
                found.setdefault(case, word)
    offers = [Offer(case, word, CASE_POINTS[case]) for case, word in found.items()]
    return sorted(offers, key=lambda offer: (-offer.points, CASES.index(offer.case)))
