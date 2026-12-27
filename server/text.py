"""Text that one page sends and the others get to see."""

import json
import unicodedata
from typing import Any

# The Unicode classes of the marks that begin and end a direction of reading
_TURN_ROUND = frozenset({"LRE", "RLE", "LRO", "RLO", "PDF", "LRI", "RLI", "FSI", "PDI"})


def encodable(data: Any) -> Any:
    """The same JSON value without halves of characters.

    JSON can hold the first half of an emoji, for example when a page cuts a
    text at a fixed length. UTF-8 cannot, so every answer that repeats such a
    text would fail, also the list of games that all visitors ask for.
    """
    return json.loads(json.dumps(data, ensure_ascii=False).encode("utf-8", "ignore"))


def one_line(text: str) -> str:
    """The text in one line, without marks that turn round the order of reading.

    Such a mark in a name would also change how the text beside the name reads.
    Other hidden marks stay: they hold an emoji of several parts together, and
    some languages need them.
    """
    shown = []
    for character in text:
        if unicodedata.category(character) in ("Cc", "Zl", "Zp"):  # new lines and other controls
            shown.append(" ")
        elif unicodedata.bidirectional(character) not in _TURN_ROUND:
            shown.append(character)
    return " ".join("".join(shown).split())
