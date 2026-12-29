"""A file of the words that players wanted and the dictionary lacks, or the other way round.

Each line holds the day, the outcome and the word, separated by tabs. The name
of the player and the room stay out, so a line says nothing about a person.
The page of server/admin.py shows the words, and so does ``python -m
tools.refused_words``.
"""

import datetime
import logging
import os
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterable, List, Optional, Tuple

logger = logging.getLogger(__name__)

OUTCOMES = ("refused", "approved", "challenged")

PATH_ENV = "SCRABBLE_WORD_LOG"
# Some 200,000 lines, from many addresses: limits.WORDS_PER_DAY holds for each
MAX_BYTES = 5_000_000


Entry = Tuple[str, str, str]  # day, outcome, word


@dataclass
class Word:
    """A word of the file, with the number of games for each outcome."""

    word: str
    refused: int = 0
    approved: int = 0  # all players accepted it, although the list lacks it
    challenged: int = 0  # the computer played it, and a player doubted it
    last: str = ""  # the newest day


@dataclass
class Report:
    """What the file says to whoever keeps the word list."""

    wanted: List[Word] = field(default_factory=list)  # players tried them, the list lacks them
    settled: List[str] = field(default_factory=list)  # tried once, and the list holds them by now
    disputed: List[Word] = field(default_factory=list)  # challenged, and the list holds them


def report(entries: Iterable[Entry], known: Callable[[str], bool]) -> Report:
    """Count the words; *known* tells whether the word list holds one today.

    Approved words come first, because real speakers vouched for them, and then
    those that most games refused.
    """
    words: Dict[str, Word] = {}
    for day, outcome, text in entries:
        word = words.setdefault(text, Word(text))
        setattr(word, outcome, getattr(word, outcome) + 1)
        word.last = max(word.last, day)
    found = Report()
    for word in sorted(words.values(), key=lambda w: (-w.approved, -w.refused, w.word)):
        if not known(word.word):
            if word.refused or word.approved:
                found.wanted.append(word)
        elif word.challenged:
            found.disputed.append(word)
        else:
            found.settled.append(word.word)
    found.settled.sort()
    found.disputed.sort(key=lambda w: (-w.challenged, w.word))
    return found


class WordLog:
    """Appends words to the file, or does nothing when there is no path."""

    def __init__(self, path: Optional[str], max_bytes: int = MAX_BYTES):
        self.path = path
        self.max_bytes = max_bytes

    def add(self, outcome: str, words: Iterable[str]) -> None:
        """Write the words down as "refused", "approved" or "challenged".

        A file that cannot be written costs the owner some statistics; it must
        not cost the players their game, so the error is only logged.
        """
        if self.path is None:
            return
        today = datetime.date.today().isoformat()
        try:
            os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as f:
                if f.tell() < self.max_bytes:
                    f.writelines(f"{today}\t{outcome}\t{word}\n" for word in words)
        except OSError as e:
            logger.warning("Could not write to the word log %s: %s", self.path, e)

    def read(self) -> List[Entry]:
        """All lines of the file; one that broke off, because the disk was full, is left out."""
        if self.path is None or not os.path.exists(self.path):
            return []
        entries = []
        with open(self.path, "rb") as f:
            for line in f:
                try:
                    entry = tuple(line.decode().rstrip("\n").split("\t"))
                except UnicodeDecodeError:  # it broke off inside a letter
                    continue
                if len(entry) == 3 and entry[1] in OUTCOMES:
                    entries.append(entry)
        return entries
