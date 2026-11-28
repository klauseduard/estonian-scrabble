"""Parse Vabamorf's lexicon file fs_lex into lemmas the generator can inflect.

fs_lex (github.com/Filosoft/vabamorf, dct/data/mrf/fs_lex, LGPL) holds one
lemma per line, written as its principal parts with phonetic markup:

    lisa:0094|m<aan_t<ee!\\S\\.26+9!%ee>e[I%
    vvsv:0093|**ole[MA <oll[A ole[B ...!\\V\\.36!
    vvsm:0093|<aastati!\\D\\!

Before the "|" is a source tag that this module ignores. The first token after
it is the lemma: "<", "]", "?", "~" and "^" mark stress and quantity, "_" marks
a compound seam, a leading "**" marks an irregular paradigm, and a verb stem is
followed by "[MA" (the lemma is the stem plus "ma"). Between backslashes comes
the part-of-speech tag; a number after it (".26") is the inflection type, so a
lemma without one does not inflect.

This module has no EstNLTK dependency, so the normal test suite covers it.
"""

import re
from dataclasses import dataclass
from enum import Enum
from typing import Optional


class Kind(Enum):
    """How the generator inflects a lemma."""

    VERB = "verb"
    NOMINAL = "nominal"
    FIXED = "fixed"


@dataclass(frozen=True)
class Entry:
    lemma: str
    pos: str
    kind: Kind
    compound: bool


class FsLexParseError(ValueError):
    """A line that does not have the fs_lex shape at all."""


# Part-of-speech tag, then an optional inflection type ("\S\.26", "\D\").
_POS_RE = re.compile(r"!\\([A-Za-z]+)\\(\.\d)?")
_TOKEN_END_RE = re.compile(r"[ !(\[,]")
_MARKUP_RE = re.compile(r"[<\]?~^]")
_PLURAL_RE = re.compile(r"#([^#\[]+)\[([A-Z]+)#")
# Digits and slashes ("1/16-fin<aal") can never reach a Scrabble board.
_UNPLAYABLE_RE = re.compile(r"[0-9/]")


def parse_line(line: str) -> Optional[Entry]:
    """Parse one fs_lex line.

    Returns None for a line that is deliberately excluded: an empty line, a
    proper noun (an "H" in the tag), or a particle verb such as
    "v<äl]ja=<and[MA" (välja andma), whose "=" joins two words that a
    Scrabble board cannot hold. Raises FsLexParseError for a malformed line.
    """
    line = line.strip()
    if not line:
        return None
    _source, bar, body = line.partition("|")
    if not bar:
        raise FsLexParseError(f"no '|' separator: {line[:60]!r}")
    pos_match = _POS_RE.search(body)
    if pos_match is None:
        raise FsLexParseError(f"no part-of-speech tag: {line[:60]!r}")
    pos, inflection_type = pos_match.group(1), pos_match.group(2)
    if "H" in pos:
        return None

    body = body.lstrip("*")
    plural = _PLURAL_RE.search(body) if body.startswith("(") else None
    if plural:
        # A plural-only noun: "(anne) #<andme[D#" is andmed. The synthesizer
        # knows it by the plural nominative between the "#" marks, where
        # "[D" stands for the ending "d"; the parenthesised singular would
        # give the paradigm of the homonym anne ("talent") instead.
        stem_part, ending = plural.group(1), plural.group(2)
        token = stem_part + ending.lower()
    else:
        token = _TOKEN_END_RE.split(body, maxsplit=1)[0]
    if "=" in token or _UNPLAYABLE_RE.search(token):
        return None
    stem = _MARKUP_RE.sub("", token)
    compound = "_" in stem
    stem = stem.replace("_", "")
    if not stem or not stem.replace("-", "").isalpha():
        raise FsLexParseError(f"no lemma in first token {token!r}: {line[:60]!r}")

    if "V" in pos:
        if not body[len(token) :].startswith("[MA"):
            raise FsLexParseError(f"verb without [MA marker: {line[:60]!r}")
        return Entry(stem + "ma", pos, Kind.VERB, compound)
    kind = Kind.NOMINAL if inflection_type else Kind.FIXED
    return Entry(stem, pos, kind, compound)
