"""What a word on the board can be a form of: its lemmas, and which form of each.

One string of letters is often several words: "väil" is the nominative of
*väil* and the adessive of *väi*, and "maja" stands in three cases of one word.
The index keeps every such reading and never chooses one.

It is a word graph (game/dawg.py) of strings that say a form and one reading:
the form in lowercase, a mark for the kind of form, and how to get the lemma
from the form (how many letters to cut, and what to append). Regular words
share these recipes, so 3.3 million readings fit into 4.5 megabytes. The mark
comes first, because the search of the computer asks for the cases of many
thousand words, and then it need not read any further.

tools/build_forms.py writes the file. The game needs no language tool to read it.
"""

import os
from typing import Dict, Iterable, List, NamedTuple, Set, Tuple

from tools.patch_dictionary import DICT_DIR

from .dawg import Dawg

# The codes of Vabamorf in the order in which Estonian grammars list the cases
CASES = ("n", "g", "p", "ill", "in", "el", "all", "ad", "abl", "tr", "ter", "es", "ab", "kom")
# "adt" is the short illative (majja, jõkke), beside "sg ill" (majasse)
NOMINAL_CODES = tuple(f"{number} {case}" for number in ("sg", "pl") for case in CASES) + ("adt",)
# The verb form codes of Vabamorf's category table (filosoft.ee
# html_morf_et/morfoutinfo.html section 4, plus "neg me", "neg tud" and "neg"
# from Filosoft/vabamorf doc/kategooriad.md).
VERB_CODES = (
    "b d da des ge gem gu ks ksid ksime ksin ksite ma maks mas mast mata me n "
    "nud nuks nuksid nuksime nuksin nuksite nuvat o s sid sime sin site ta tagu "
    "taks takse tama tav tavat te ti tud tuks tuvat v vad vat"
).split() + [
    "neg",
    "neg ge",
    "neg gem",
    "neg gu",
    "neg ks",
    "neg me",
    "neg nud",
    "neg nuks",
    "neg o",
    "neg tud",
    "neg vat",
]
# Words that do not inflect are told by their part of speech: adverb,
# interjection, adjective, attribute in the genitive, adposition, conjunction
WORD_CLASSES = ("D", "I", "A", "G", "K", "J")

FORMS_FILE = os.path.join(DICT_DIR, "forms.marshal")

# Marks that no word holds: capital letters, digits and characters without a meaning
_CASE_MARKS = {case: chr(ord("A") + i) for i, case in enumerate(CASES)}
_NUMBERS = {"sg": "1", "pl": "2"}
_MARKS: Dict[str, str] = {
    **{f"{n} {case}": _CASE_MARKS[case] + digit for n, digit in _NUMBERS.items() for case in CASES},
    "adt": _CASE_MARKS["ill"] + "3",
    **{code: chr(0xE000 + i) for i, code in enumerate(VERB_CODES)},
    **{letter: chr(0xE100 + i) for i, letter in enumerate(WORD_CLASSES)},
}
_CODES = {mark: code for code, mark in _MARKS.items()}
_ORDER = {code: i for i, code in enumerate((*NOMINAL_CODES, *VERB_CODES, *WORD_CLASSES))}


class FormIndexUnavailableError(RuntimeError):
    """The file with the forms is missing.

    Deliberately an error: an empty index would tell every player that no word
    of theirs has a case, which looks like a rule and not like a fault.
    """


class Reading(NamedTuple):
    lemma: str
    code: str  # of NOMINAL_CODES, VERB_CODES or WORD_CLASSES


def case_of(code: str) -> str:
    """The case that a nominal code names."""
    return "ill" if code == "adt" else code.split()[1]


def _encode(form: str, reading: Reading) -> str:
    shared = len(os.path.commonprefix([form, reading.lemma]))
    cut = chr(ord("0") + len(form) - shared)
    return form + _MARKS[reading.code] + cut + reading.lemma[shared:]


class FormIndex:
    def __init__(self, dawg: Dawg):
        self._dawg = dawg

    @classmethod
    def build(cls, readings: Dict[str, Iterable[Reading]]) -> "FormIndex":
        """Make the index from the readings of each form."""
        strings: Set[str] = {_encode(form, r) for form, its in readings.items() for r in its}
        return cls(Dawg.build(sorted(strings)))

    @classmethod
    def load(cls, path: str = FORMS_FILE) -> "FormIndex":
        if not os.path.exists(path):
            raise FormIndexUnavailableError(
                f"{path} is missing. Build it with tools/build_forms.py, see the head of that file."
            )
        return cls(Dawg.load(path))

    def save(self, path: str = FORMS_FILE) -> None:
        self._dawg.save(path)

    def _ways(self, word: str) -> Dict[str, int]:
        """What follows the word in the graph: the marks of its forms, and longer words."""
        node = self._dawg.root
        for letter in word.lower():
            node = self._dawg.edges[node].get(letter)
            if node is None:
                return {}
        return self._dawg.edges[node]

    def cases_of(self, word: str) -> Tuple[str, ...]:
        """The cases of a form in the traditional order; none for a verb or an adverb."""
        ways = self._ways(word)
        return tuple(case for case in CASES if _CASE_MARKS[case] in ways)

    def readings_of(self, word: str) -> List[Reading]:
        """Every reading of a form. The word itself as a lemma comes first."""
        word = word.lower()
        found = []
        for mark, node in self._ways(word).items():
            if mark.islower():
                continue  # the next letter of a longer word
            if mark in _CASE_MARKS.values():
                starts = [(mark + digit, n) for digit, n in self._dawg.edges[node].items()]
            else:
                starts = [(mark, node)]
            for whole, start in starts:
                for cut, rest in self._dawg.edges[start].items():
                    stem = word[: len(word) - (ord(cut) - ord("0"))]
                    found += [Reading(stem + end, _CODES[whole]) for end in self._endings(rest)]
        return sorted(found, key=lambda r: (r.lemma != word, r.lemma, _ORDER[r.code]))

    def _endings(self, node: int, so_far: str = "") -> List[str]:
        here = [so_far] if self._dawg.finals[node] else []
        for letter, child in self._dawg.edges[node].items():
            here += self._endings(child, so_far + letter)
        return here

    def lemmas_in_case(self, word: str, case: str) -> List[str]:
        """The lemmas that have the word in this case, if it can be a form of several words.

        Empty if all readings belong to one word: then there is nothing to tell apart.
        """
        readings = self.readings_of(word)
        if len({reading.lemma for reading in readings}) < 2:
            return []
        nominal = [r for r in readings if r.code in NOMINAL_CODES]
        return sorted({r.lemma for r in nominal if case_of(r.code) == case})

    def __len__(self) -> int:
        return len(self._dawg)
