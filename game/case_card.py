"""The rules that make a case game out of Scrabble: the numbers and the offers.

Two things differ from the classic game. The four letters that almost only
loanwords have lie beside the board, and anybody may use one of them in a move
as if it were on the rack. And every player has a card with the fourteen cases:
after a move, one case of the words that it formed can be claimed for points,
each case once in a game.

GameState keeps the supply and the cards. This module says what a claim is
worth, for the state and for the computer that chooses a move.
"""

from dataclasses import dataclass
from typing import Iterable, List, Mapping, NamedTuple, Optional, Tuple

from .cases import CASES, CaseIndex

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


class Group(NamedTuple):
    """Cases that bring extra points once enough of them are claimed."""

    key: str
    cases: Tuple[str, ...]
    needed: int
    points: int


CASE_GROUPS = (
    Group("pohi", ("n", "g", "p"), 3, 5),
    Group("sise", ("ill", "in", "el"), 3, 15),
    Group("valis", ("all", "ad", "abl"), 3, 15),
    Group("muud", ("tr", "ter", "es", "ab", "kom"), 3, 15),
)


@dataclass(frozen=True)
class Offer:
    """A case that a player can claim for the move on the board."""

    case: str
    word: str
    points: int
    group: Optional[str] = None  # the group that this claim completes
    group_points: int = 0

    @property
    def total(self) -> int:
        return self.points + self.group_points


def offers_for(words: Iterable[str], card: Mapping[str, str], index: CaseIndex) -> List[Offer]:
    """What a player with this card can claim for a move that formed *words*, best first.

    A case that several of the words show is offered once, for the first of them.
    """
    found = {}
    for word in words:
        for case in index.cases_of(word):
            if case not in card:
                found.setdefault(case, word)
    offers = [_offer(case, word, card) for case, word in found.items()]
    return sorted(offers, key=lambda offer: (-offer.total, CASES.index(offer.case)))


def _offer(case: str, word: str, card: Mapping[str, str]) -> Offer:
    group = next(group for group in CASE_GROUPS if case in group.cases)
    claimed = sum(other in card for other in group.cases)
    if claimed + 1 == group.needed:
        return Offer(case, word, CASE_POINTS[case], group.key, group.points)
    return Offer(case, word, CASE_POINTS[case])
