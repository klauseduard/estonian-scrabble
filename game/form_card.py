"""The rules that make a form game (Vormimäng) out of Scrabble: the numbers and the offers.

Two things differ from the classic game. The four letters that almost only
loanwords have lie beside the board, and anybody may use one of them in a move
as if it were on the rack. And there are two cards, common to all players: one
has a field for each of the fourteen cases, the other for fourteen forms of the
verb. After a move, one field that its words fit can be claimed for points. Each
field can be claimed once in a game, by whoever comes first.

GameState keeps the supply and the cards. This module says what a claim is
worth, for the state and for the computer that chooses a move.
"""

from dataclasses import dataclass
from typing import Container, Iterable, List, NamedTuple

from .forms import FormIndex

# In the order in which they lie beside the board
FOREIGN_LETTERS = ("f", "š", "z", "ž")

# By how hard a form is on the board, not by how often people use it: -ga needs
# one of the two G tiles. Computers that play each other claim the easy ones in
# every game, and most of the hard ones of the verb in one game of three
# (tools/simulate_games.py)
_EASY, _MEDIUM, _HARD = 5, 10, 15
FIELD_POINTS = {
    **dict.fromkeys(("n", "g", "p", "imperative"), _EASY),
    **dict.fromkeys(("ill", "in", "ad"), _MEDIUM),
    **dict.fromkeys(("1sg", "2sg", "3sg", "past", "participle"), _MEDIUM),
    **dict.fromkeys(("el", "all", "abl", "tr", "ter", "es", "ab", "kom"), _HARD),
    **dict.fromkeys(("1pl", "2pl", "3pl"), _HARD),
    **dict.fromkeys(("impersonal", "conditional", "supine", "da", "des"), _HARD),
}

# Of two fields with the same points the one that comes up less often is the
# better one. The order is that of the simulated games.
_RAREST_FIRST = (
    *("des", "3pl", "2pl", "conditional", "supine", "1pl", "impersonal", "da"),
    *("kom", "ter", "es", "tr", "ab", "abl", "all", "el"),
    *("participle", "3sg", "1sg", "past", "2sg"),
    *("ad", "ill", "in"),
    *("n", "g", "p", "imperative"),
)


class Claim(NamedTuple):
    """Who has claimed a field, and with which word."""

    player: int  # the index of the player
    word: str


@dataclass(frozen=True)
class Offer:
    """A field that a player can claim for the move on the board."""

    field: str
    word: str
    points: int


def offers_for(words: Iterable[str], taken: Container[str], index: FormIndex) -> List[Offer]:
    """What can be claimed for a move that formed *words*, the best first.

    *taken* are the fields that somebody has claimed already. A field that
    several of the words fit is offered once, for the first of them.
    """
    found = {}
    for word in words:
        for field in index.fields_of(word):
            if field not in taken:
                found.setdefault(field, word)
    offers = [Offer(field, word, FIELD_POINTS[field]) for field, word in found.items()]
    return sorted(offers, key=lambda offer: (-offer.points, _RAREST_FIRST.index(offer.field)))
