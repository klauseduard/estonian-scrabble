"""Generate every inflected form of every lemma in Vabamorf's lexicon.

The generated lexicon is the alternative to the Hunspell dictionary, selected
with SCRABBLE_LEXICON=generated (see wordlist.make_wordlist). Hunspell decides
what a word is with flags and compound rules; this list holds exactly the forms
of the lemmas that fs_lex lists, so a compound is a word only when the lexicon
knows it, and each lemma is inflected from its own paradigm.

Steps:

1. Download fs_lex from a pinned commit of Filosoft/vabamorf into dict/ and
   verify its SHA-256, so the list never changes without a code change.
2. Parse it (tools/fs_lex.py), dropping proper nouns and particle verbs.
3. Inflect each lemma with EstNLTK's Vabamorf synthesizer: all 29 nominal
   codes for nominals, all 58 verb codes for verbs, the lemma alone for
   words that do not inflect.
4. Keep the playable forms (tools/word_forms.py) and check that known forms
   are present and known defects are absent.
5. Write dict/generated_forms.txt (no clitics; tools/build_dawg.py adds them),
   dict/generated_no_clitic.txt (forms that already end in a clitic, such as
   midagi) and dict/generated_forms.json with provenance and counts.

EstNLTK is a build-time dependency only (55 packages, Python 3.12), so run:

    uv run --python 3.12 --isolated --no-dev --with estnltk==1.7.5 \\
        python -m tools.build_wordlist

Then build the DAWG the server loads:

    uv run --python 3.12 --isolated python -m tools.build_dawg --source generated
"""

import collections
import hashlib
import json
import logging
import os
import time
import urllib.request
from typing import Dict, Iterable, List, Set

from tools.build_dawg import _load_blocked
from tools.fs_lex import Entry, FsLexParseError, Kind, parse_line
from tools.patch_dictionary import DICT_DIR
from tools.word_forms import is_playable

logger = logging.getLogger(__name__)

# The last commit that changed fs_lex (2024-02-23). Pinning the commit and
# the hash means an upstream edit cannot change the word list unnoticed.
FS_LEX_COMMIT = "d685f9fa6f4c081afe66d468d0b966981823231d"
FS_LEX_SHA256 = "79da663c67c8d49dd3ae3ed7a937b7da9c754aa1e376bb5a234b95d2abf35c90"
FS_LEX_URL = (
    f"https://raw.githubusercontent.com/Filosoft/vabamorf/{FS_LEX_COMMIT}/dct/data/mrf/fs_lex"
)
FS_LEX_FILE = os.path.join(DICT_DIR, "fs_lex")
FORMS_FILE = os.path.join(DICT_DIR, "generated_forms.txt")
METADATA_FILE = os.path.join(DICT_DIR, "generated_forms.json")
NO_CLITIC_FILE = os.path.join(DICT_DIR, "generated_no_clitic.txt")

# A format change upstream would show up as lines the parser rejects; above
# this share, the list would shrink silently, so the build stops instead.
MAX_PARSE_FAILURE_SHARE = 0.01

_CASES = ("n", "g", "p", "ill", "in", "el", "all", "ad", "abl", "tr", "ter", "es", "ab", "kom")
NOMINAL_CODES = tuple(f"{number} {case}" for number in ("sg", "pl") for case in _CASES) + ("adt",)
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

# Forms the list must contain: regular and irregular paradigms, a genitive
# compound, and the short plurals that the Hunspell clone of maantee lacks.
KNOWN_FORMS = (
    "jalgpalli",
    "raudteed",
    "maanteid",
    "maanteil",
    "teeb",
    "tegi",
    "on",
    "oli",
    "läks",
    "nägi",
    "andmeid",
    "ilusaim",
    "mõlemad",
    "üksteise",
    "iseenda",
    "ärge",
    "ei",
)
# Forms the list must not contain: the verb forms that the Hunspell clone of
# maantee inherited from tee (tegema), and a compound no lexicon lists.
KNOWN_NON_FORMS = ("maanteeb", "maanteeme", "laudmaja")


class BuildError(RuntimeError):
    """The build would produce a list that looks valid but is wrong."""


def fetch_fs_lex(path: str = FS_LEX_FILE) -> str:
    """Download fs_lex at the pinned commit unless a verified copy exists."""
    if not os.path.exists(path):
        logger.info("Downloading fs_lex at %s", FS_LEX_COMMIT[:7])
        os.makedirs(os.path.dirname(path), exist_ok=True)
        urllib.request.urlretrieve(FS_LEX_URL, path)
    with open(path, "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    if digest != FS_LEX_SHA256:
        raise BuildError(
            f"{path} has SHA-256 {digest}, expected {FS_LEX_SHA256}. Delete it to download "
            f"the pinned version again, or update FS_LEX_COMMIT and FS_LEX_SHA256."
        )
    return path


def parse_fs_lex(lines: Iterable[str]) -> List[Entry]:
    """Parse all lines, failing when too many are unreadable."""
    entries: List[Entry] = []
    total = failures = 0
    for line in lines:
        total += 1
        try:
            entries.extend(parse_line(line))
        except FsLexParseError as e:
            failures += 1
            logger.debug("skipped: %s", e)
    if total and failures / total > MAX_PARSE_FAILURE_SHARE:
        raise BuildError(
            f"{failures} of {total} fs_lex lines failed to parse; the format may have changed"
        )
    logger.info("Parsed %d lines: %d entries, %d unreadable", total, len(entries), failures)
    return entries


def generate_forms(entries: Iterable[Entry], synthesize) -> Dict[str, Set[str]]:
    """Inflect each entry. Returns the forms of each lemma, including the lemma.

    ``synthesize(lemma, code, pos)`` returns a list of forms; it is a
    parameter so that the caller supplies the EstNLTK binding.
    """
    paradigms: Dict[str, Set[str]] = collections.defaultdict(set)
    for entry in entries:
        forms = paradigms[entry.lemma]
        forms.add(entry.lemma)
        if entry.kind is Kind.VERB:
            for code in VERB_CODES:
                forms.update(synthesize(entry.lemma, code, "V"))
        elif entry.kind is Kind.NOMINAL:
            # No part of speech: a lemma tagged SA or AS has one paradigm,
            # and the synthesizer picks it from the lexicon.
            for code in NOMINAL_CODES:
                forms.update(synthesize(entry.lemma, code, ""))
    return paradigms


def forms_with_clitic(entries: Iterable[Entry], paradigms: Dict[str, Set[str]]) -> Set[str]:
    """Forms that already end in the clitic -gi/-ki, so must not get a second one.

    These are the forms of pronouns (midagi, kellegi) and of words that do
    not inflect (isegi, ikkagi), whose -gi is part of the word. The string
    alone cannot tell them apart from an ordinary genitive such as jaki or
    koogi, which does take a clitic (jakigi), so the lexicon entry decides.
    """
    return {
        form
        for entry in entries
        if entry.kind is Kind.FIXED or "P" in entry.pos
        for form in paradigms[entry.lemma]
        if form.endswith(("gi", "ki"))
    }


def check_known_forms(forms: Set[str]) -> None:
    """Fail when a known form is missing or a known non-form is present."""
    missing = [f for f in KNOWN_FORMS if f not in forms]
    present = [f for f in KNOWN_NON_FORMS if f in forms]
    if missing or present:
        raise BuildError(f"known forms missing: {missing}; known non-forms present: {present}")


def build_wordlist() -> str:
    """Run the whole build. Returns the path of the forms file."""
    from estnltk import __version__ as estnltk_version
    from estnltk.vabamorf.morf import synthesize as vabamorf_synthesize

    def synthesize(lemma: str, code: str, pos: str) -> List[str]:
        return vabamorf_synthesize(lemma, code, pos, guess=False)

    t0 = time.monotonic()
    with open(fetch_fs_lex(), encoding="utf-8") as f:
        entries = parse_fs_lex(f)
    paradigms = generate_forms(entries, synthesize)

    blocked = _load_blocked()
    forms = {form for group in paradigms.values() for form in group if is_playable(form, blocked)}
    check_known_forms(forms)

    no_clitic = forms_with_clitic(entries, paradigms) & forms

    with open(FORMS_FILE, "w", encoding="utf-8") as f:
        f.writelines(form + "\n" for form in sorted(forms))
    with open(NO_CLITIC_FILE, "w", encoding="utf-8") as f:
        f.writelines(form + "\n" for form in sorted(no_clitic))

    entries_by_kind = collections.Counter(e.kind.value for e in entries)
    uninflected = collections.Counter(
        e.kind.value for e in entries if e.kind is not Kind.FIXED and len(paradigms[e.lemma]) == 1
    )
    metadata = {
        "fs_lex_commit": FS_LEX_COMMIT,
        "fs_lex_sha256": FS_LEX_SHA256,
        "estnltk_version": estnltk_version,
        "entries": dict(entries_by_kind),
        "lemmas": len(paradigms),
        "inflecting_entries_without_generated_forms": dict(uninflected),
        "forms": len(forms),
        "forms_that_take_no_clitic": len(no_clitic),
        "clitics": False,
    }
    with open(METADATA_FILE, "w", encoding="utf-8") as f:
        json.dump(metadata, f, indent=2, ensure_ascii=False)
        f.write("\n")
    logger.info(
        "Wrote %d forms of %d lemmas to %s in %.0f s",
        len(forms),
        len(paradigms),
        FORMS_FILE,
        time.monotonic() - t0,
    )
    return FORMS_FILE


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s - %(message)s")
    build_wordlist()
