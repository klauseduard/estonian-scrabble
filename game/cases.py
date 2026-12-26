"""Which cases a word on the board can stand in.

The index is a word graph (game/dawg.py) of every declined form with a capital
letter behind it for each of its cases: majaD, majaE and so on. The forms
themselves are in lowercase, so the two never mix. A form keeps all its cases,
because "maja" is a nominative, a genitive and a partitive at once.

tools/build_cases.py writes the file. The game needs no language tool to read it.
"""

import os
from typing import Dict, Iterable, Tuple

from tools.patch_dictionary import DICT_DIR

from .dawg import Dawg

# The codes of Vabamorf in the order in which Estonian grammars list the cases
CASES = ("n", "g", "p", "ill", "in", "el", "all", "ad", "abl", "tr", "ter", "es", "ab", "kom")
CASE_FILE = os.path.join(DICT_DIR, "cases.marshal")
_MARKS = {case: chr(ord("A") + i) for i, case in enumerate(CASES)}


class CaseIndexUnavailableError(RuntimeError):
    """The file with the cases is missing.

    Deliberately an error: an empty index would tell every player that no word
    of theirs has a case, which looks like a rule and not like a fault.
    """


class CaseIndex:
    def __init__(self, dawg: Dawg):
        self._dawg = dawg

    @classmethod
    def build(cls, cases: Dict[str, Iterable[str]]) -> "CaseIndex":
        """Make the index from the cases of each form."""
        marked = (form + _MARKS[case] for form, its in cases.items() for case in its)
        return cls(Dawg.build(sorted(marked)))

    @classmethod
    def load(cls, path: str = CASE_FILE) -> "CaseIndex":
        if not os.path.exists(path):
            raise CaseIndexUnavailableError(
                f"{path} is missing. Build it with tools/build_cases.py, see the head of that file."
            )
        return cls(Dawg.load(path))

    def save(self, path: str = CASE_FILE) -> None:
        self._dawg.save(path)

    def cases_of(self, word: str) -> Tuple[str, ...]:
        """The cases of a form in the traditional order; none for a verb or an adverb."""
        node = self._dawg.root
        for letter in word.lower():
            node = self._dawg.edges[node].get(letter)
            if node is None:
                return ()
        ways = self._dawg.edges[node]
        return tuple(case for case in CASES if _MARKS[case] in ways)

    def __len__(self) -> int:
        return len(self._dawg)
