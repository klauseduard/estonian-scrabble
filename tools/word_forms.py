"""Rules shared by every builder of a word list: what a playable form is, and clitics.

The strict Hunspell DAWG (tools/build_dawg.py) and the generated lexicon
(tools/build_wordlist.py) must agree on what may appear on the board, or the
measurement in tools/measure_lexicons.py compares filters instead of lexicons.
"""

import re
from typing import Set

from game.constants import VOWELS

PLAYABLE = "abdefghijklmnoprstuvzõäöüšž"
MAX_LENGTH = 15
WORD_RE = re.compile(f"[{PLAYABLE}]{{2,{MAX_LENGTH}}}$")

# The clitic -gi/-ki ("also", "even") attaches to any inflected form. It is
# -ki after a letter for a voiceless sound, as Estonian spelling writes it:
# the plosives b, d, g are voiceless in Estonian despite their letters, and
# the Hunspell et_EE rules agree (-bki, -vadki, -ksidki; -tavgi, -tagugi).
_KI_AFTER = frozenset("kptgbdshfšzž")


def is_playable(form: str, blocked: Set[str]) -> bool:
    """Whether a form may be a Scrabble word: playable letters, 2–15 long, a vowel."""
    return bool(WORD_RE.fullmatch(form)) and bool(VOWELS & set(form)) and form not in blocked


def with_clitic(form: str) -> str:
    """The form with the clitic -gi or -ki appended."""
    return form + ("ki" if form[-1] in _KI_AFTER else "gi")
