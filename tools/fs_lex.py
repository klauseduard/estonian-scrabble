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

A few lines list explicit forms instead of principal parts: tables that
start with "--" (the negation verb ei/ära, the pronoun iseenese), lemmas
known only from their genitive ("$sg_g$ mõlema"), and single forms between
"#" marks ("#kuulukse#").

This module has no EstNLTK dependency, so the normal test suite covers it.
"""

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional, Tuple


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
    # The principal parts on the line, lemma first, and the inflection type.
    # They describe the entry without identifying it, so equality ignores them.
    parts: Tuple[str, ...] = field(default=(), compare=False)
    inflection: Optional[int] = field(default=None, compare=False)

    def expected_forms(self) -> Optional[Dict[str, str]]:
        """The forms, by Vabamorf form code, that the lexicon line itself states.

        They exist to check a paradigm that the synthesizer guessed, because a
        guess goes by the word's ending and can pick the wrong type (friikas:
        friikase for friika). None means that this inflection type has no rule
        here, so nothing on the line can confirm a guess.
        """
        if self.kind is Kind.VERB and self.inflection in (27, 28):
            third_person = [p for p in self.parts[1:] if p.endswith("b")]
            return {"b": third_person[0] if third_person else self.lemma[:-2] + "b"}
        if self.kind is not Kind.NOMINAL or not self.parts:
            return None
        parts = self.parts
        if self.inflection == 22 and len(parts) == 3:
            return {"sg g": parts[2], "sg p": parts[1]}
        if self.inflection == 2:
            return {"sg g": parts[-1], "sg p": parts[-1] + "t"}
        if self.inflection in (1, 16) and len(parts) == 1:
            return {"sg g": parts[0], "sg p": parts[0] + "t"}
        if self.inflection == 12 and len(parts) == 3:
            return {"sg g": parts[1], "sg p": parts[2]}
        return None


class FsLexParseError(ValueError):
    """A line that does not have the fs_lex shape at all."""


# Part-of-speech tag, then an optional inflection type ("\S\.26", "\D\").
# Two verb lines write the tag without backslashes ("!V.34!").
_POS_RE = re.compile(r"!\\?([A-Z][A-Za-z]*)\\?(?:\.(\d+))?")
_TOKEN_END_RE = re.compile(r"[ !(\[,]")
_MARKUP_RE = re.compile(r"[<\]?~^]")
_PLURAL_RE = re.compile(r"#([^#\[]+)\[([A-Z]+)#")
_SINGLE_FORM_RE = re.compile(r"#([^#]+)#")
# An ending written in capitals after "[": "är[GE" is ärge.
_ENDING_RE = re.compile(r"\[([A-Z]+)")
_FORM_CODE_RE = re.compile(r"\$[^$]*\$")
_TABLE_SEPARATOR_RE = re.compile(r"[\s,&;]+")
_GENITIVE_LEMMA = "$sg_g$"
# Digits, slashes and apostrophes ("1/16-fin<aal", "see’p") can never
# reach a Scrabble board.
_UNPLAYABLE_RE = re.compile(r"[0-9/’']")


def _clean(token: str) -> str:
    """A token without markup: endings expanded, stress marks and seams removed."""
    token = _ENDING_RE.sub(lambda m: m.group(1).lower(), token)
    return _MARKUP_RE.sub("", token).replace("_", "")


def _principal_parts(body: str) -> Tuple[str, ...]:
    """The words before the first "!", without markup: lemma, then its other stems."""
    return tuple(_clean(token) for token in body.split("!", 1)[0].split())


def _table_forms(body: str, pos: str) -> List[Entry]:
    """The explicit forms of a table line, each as an uninflected entry.

    Hyphenated pairs such as "aja_lehed-aja_kirja[D" yield no entry, because
    no tile has a hyphen.
    """
    text = _FORM_CODE_RE.sub(" ", body.split("!", 1)[0])
    tokens = [t for t in _TABLE_SEPARATOR_RE.split(text) if t and t != "--"]
    if not tokens:
        raise FsLexParseError(f"form table without forms: {body[:60]!r}")
    entries = []
    for token in tokens:
        if _UNPLAYABLE_RE.search(token):
            continue
        form = _clean(token)
        if form.isalpha():
            entries.append(Entry(form, pos, Kind.FIXED, compound="_" in token))
    return entries


def proper_noun(line: str) -> Optional[str]:
    """The lemma of a proper noun entry in lowercase, or None for any other line."""
    _source, _bar, body = line.strip().partition("|")
    pos_match = _POS_RE.search(body)
    if pos_match is None or "H" not in pos_match.group(1):
        return None
    return _clean(_TOKEN_END_RE.split(body.lstrip("*"), maxsplit=1)[0]).lower()


def parse_line(line: str) -> List[Entry]:
    """Parse one fs_lex line into the entries it defines, usually one.

    Returns no entries for a line that is deliberately excluded: an empty line,
    a proper noun (an "H" in the tag), a lemma with characters no tile has,
    or a particle verb such as "v<äl]ja=<and[MA" (välja andma), whose "="
    joins two words that a Scrabble board cannot hold. Raises
    FsLexParseError for a malformed line.
    """
    line = line.strip()
    if not line:
        return []
    _source, bar, body = line.partition("|")
    if not bar:
        raise FsLexParseError(f"no '|' separator: {line[:60]!r}")
    body = body.lstrip("*")
    pos_match = _POS_RE.search(body)
    pos = pos_match.group(1) if pos_match else ""
    if "H" in pos:
        return []
    if body.startswith("--"):
        return _table_forms(body, pos)
    if pos_match is None:
        raise FsLexParseError(f"no part-of-speech tag: {line[:60]!r}")
    inflection_type = pos_match.group(2)

    if body.startswith(_GENITIVE_LEMMA):
        # No nominative exists; the synthesizer knows the lemma by its
        # genitive (mõlema gives mõlemad, mõlemat, ...).
        body = body[len(_GENITIVE_LEMMA) :].lstrip()
    plural = _PLURAL_RE.search(body) if body.startswith("(") else None
    single = _SINGLE_FORM_RE.match(body)
    if plural:
        # A plural-only noun: "(anne) #<andme[D#" is andmed. The synthesizer
        # knows it by the plural nominative between the "#" marks, where
        # "[D" stands for the ending "d"; the parenthesised singular would
        # give the paradigm of the homonym anne ("talent") instead.
        stem_part, ending = plural.group(1), plural.group(2)
        token = stem_part + ending.lower()
    elif single:
        # One defective form, such as the verb form "#kuulukse#".
        form = _clean(single.group(1))
        if _UNPLAYABLE_RE.search(form) or not form.isalpha():
            return []
        return [Entry(form, pos, Kind.FIXED, compound=False)]
    else:
        token = _TOKEN_END_RE.split(body, maxsplit=1)[0]
    if "=" in token or _UNPLAYABLE_RE.search(token):
        return []
    stem = _MARKUP_RE.sub("", token)
    compound = "_" in stem
    stem = stem.replace("_", "")
    if not stem or not stem.replace("-", "").isalpha():
        raise FsLexParseError(f"no lemma in first token {token!r}: {line[:60]!r}")

    parts = _principal_parts(body)
    inflection = int(inflection_type) if inflection_type else None
    if "V" in pos:
        if not body[len(token) :].startswith("[MA"):
            raise FsLexParseError(f"verb without [MA marker: {line[:60]!r}")
        return [Entry(stem + "ma", pos, Kind.VERB, compound, parts, inflection)]
    if body[len(token) :].startswith("[D!"):
        # A plural-only noun again, marked on the lemma: "r<õuge[D!" is
        # rõuged. The synthesizer knows it by the plural nominative only.
        stem += "d"
    kind = Kind.NOMINAL if inflection_type else Kind.FIXED
    return [Entry(stem, pos, kind, compound, parts, inflection)]
