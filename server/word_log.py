"""A file of the words that players wanted and the dictionary lacks, or the other way round.

Each line holds the day, the outcome and the word, separated by tabs. The name
of the player and the room stay out, so a line says nothing about a person.
Read the file with ``python -m tools.refused_words``.
"""

import datetime
import logging
import os
from typing import Iterable, Optional

logger = logging.getLogger(__name__)

PATH_ENV = "SCRABBLE_WORD_LOG"
# Some 200,000 lines. The limit is there because anybody can send words.
MAX_BYTES = 5_000_000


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
