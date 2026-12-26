"""Build the AI's DAWG from the strict Scrabble dictionary (issue #40).

Two steps, both fast enough to run automatically when the dictionary
changes (~30 s total, done once and cached in dict/):

1. Unmunch: expand every .dic stem by its suffix rules into the full
   set of playable surface forms. The strict .aff is suffix-only (no
   prefixes, no continuation flags, no compounding), so single-level
   suffix application is the complete expansion — ~10.7M words.
2. Build a DAWG (game/dawg.py) from the sorted words and marshal it
   to dict/dawg_strict.marshal (~1 MB — Estonian inflection paradigms
   share suffixes almost perfectly).

Filters mirror WordList.strict.is_valid_word: playable alphabet only,
length 2–15, no blocked words, no vowelless words.

With ``--source generated`` the DAWG is built instead from the flat list
that tools/build_wordlist.py generates with Vabamorf, and written to
dict/dawg_generated.marshal for GeneratedWordList. ``--clitics`` adds the
-gi/-ki form of each entry (kasski, onadki). The game leaves them out since
December 2026: they were 2.3 of 5.5 million forms, and no dictionary lists
them. Words such as keegi and midagi are entries of their own and stay;
data/clitic_words.txt adds those that the lexicon lacks (ühtegi, raasugi).

Usage: python -m tools.build_dawg [--source strict|generated] [--clitics]
"""

import argparse
import logging
import os
import re
import time
from typing import Iterable, Optional, Set

from game.dawg import Dawg
from tools.patch_dictionary import DICT_DIR, STRICT_BASE
from tools.word_forms import PLAYABLE, VOWELS, WORD_RE, is_playable, with_clitic

logger = logging.getLogger(__name__)

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BLOCKED_FILE = os.path.join(_REPO_ROOT, "data", "blocked_words.txt")
# Words in -gi/-ki that are words of their own and that the lexicon lacks
CLITIC_WORDS_FILE = os.path.join(_REPO_ROOT, "data", "clitic_words.txt")
DAWG_FILE = os.path.join(DICT_DIR, "dawg_strict.marshal")
GENERATED_FORMS_FILE = os.path.join(DICT_DIR, "generated_forms.txt")
GENERATED_NO_CLITIC_FILE = os.path.join(DICT_DIR, "generated_no_clitic.txt")
# The compounds that Estonian Wikipedia attests but fs_lex lacks, written by
# tools/attested_compounds.py. Optional, like the blocklist: without it the
# generated list holds the fs_lex forms alone.
ATTESTED_FORMS_FILE = os.path.join(DICT_DIR, "attested_forms.txt")
# Forms with a doubled clitic. The AI would find them, and its moves cannot
# be challenged, so the build stops if the no-clitic list failed to block them.
_DOUBLE_CLITIC_FORMS = ("midagigi", "keegigi", "isegigi", "kunagigi")

SOURCES = ("strict", "generated")
_DAWG_NAMES = {"strict": "dawg_strict.marshal", "generated": "dawg_generated.marshal"}
_WORD_RE = WORD_RE


def _load_clitic_words() -> Set[str]:
    """The words of data/clitic_words.txt. The file belongs to the repository, so it must exist."""
    with open(CLITIC_WORDS_FILE, encoding="utf-8") as f:
        return {word for line in f if (word := line.split("#", 1)[0].strip())}


def _load_blocked() -> Set[str]:
    """Load the blocklist, distinguishing "absent" from "present but unreadable".

    An absent blocklist is a valid configuration — the DAWG is simply
    unfiltered. A blocklist that exists and still cannot be read is a real
    problem (permissions, a bad path), and used to look identical.
    """
    blocked: Set[str] = set()
    if not os.path.exists(BLOCKED_FILE):
        return blocked
    try:
        with open(BLOCKED_FILE, encoding="utf-8") as f:
            for line in f:
                word = line.split("#", 1)[0].strip()
                if word:
                    blocked.add(word.lower())
    except OSError as e:
        logger.warning(f"Could not read blocklist {BLOCKED_FILE}: {e}")
    return blocked


def unmunch_strict_dictionary(dict_dir: str = DICT_DIR) -> Set[str]:
    """Expand the strict dictionary's stems × suffix rules into all forms."""
    from spylls.hunspell import Dictionary

    d = Dictionary.from_files(os.path.join(dict_dir, STRICT_BASE))

    # Group each flag's suffix rules by condition so each distinct
    # condition regex is tested once per stem, not once per subrule.
    cond_groups = {}
    for flag, suffixes in d.aff.SFX.items():
        by_cond = {}
        for sfx in suffixes:
            by_cond.setdefault(sfx.condition, []).append((sfx.strip, sfx.add))
        groups = []
        for cond, pairs in by_cond.items():
            rx = None if cond == "." else re.compile(cond.replace("-", "\\-") + "$")
            groups.append((rx, pairs))
        cond_groups[flag] = groups

    playable_set = set(PLAYABLE)
    blocked = _load_blocked()
    words: Set[str] = set()
    fullmatch = _WORD_RE.fullmatch

    for entry in d.dic.words:
        stem = entry.stem
        # The stem itself is a valid standalone word (the strict aff has
        # no NEEDAFFIX flag).
        if fullmatch(stem):
            words.add(stem)
        if not entry.flags:
            continue
        stem_clean = set(stem) <= playable_set
        for flag in entry.flags:
            groups = cond_groups.get(flag)
            if groups is None:
                continue  # inert flag (e.g. the old compound flag Z)
            for rx, pairs in groups:
                if rx is not None and rx.search(stem) is None:
                    continue
                for strip, add in pairs:
                    if strip:
                        if not stem.endswith(strip) or len(stem) <= len(strip):
                            continue  # FULLSTRIP not set: no full strip
                        form = stem[: -len(strip)] + add
                    else:
                        form = stem + add
                    if stem_clean:
                        if 2 <= len(form) <= 15:
                            words.add(form)
                    elif fullmatch(form):
                        words.add(form)

    return {w for w in words if w not in blocked and set(w) & VOWELS}


def _read_lines(path: str) -> Set[str]:
    with open(path, encoding="utf-8") as f:
        return {line.strip() for line in f if line.strip()}


def read_generated_forms(
    path: str = GENERATED_FORMS_FILE,
    clitics: bool = False,
    blocked: Set[str] = frozenset(),
    no_clitic_path: Optional[str] = None,
) -> Set[str]:
    """Read the generated list, re-apply the filters and add clitic forms if asked.

    The filters run again because the blocklist may have changed since
    tools/build_wordlist.py ran; that build needs EstNLTK, this one does not.
    With clitics, the list of forms that already end in one (midagi, isegi)
    is required, because without it the result would hold midagigi.
    """
    no_clitic: Set[str] = set()
    if clitics:
        if no_clitic_path is None:
            no_clitic_path = os.path.join(os.path.dirname(path), "generated_no_clitic.txt")
        no_clitic = _read_lines(no_clitic_path)
    words: Set[str] = set()
    for form in _read_lines(path):
        if not is_playable(form, blocked):
            continue
        words.add(form)
        if clitics and form not in no_clitic:
            clitic_form = with_clitic(form)
            if is_playable(clitic_form, blocked):
                words.add(clitic_form)
    doubled = [f for f in _DOUBLE_CLITIC_FORMS if f in words]
    if doubled:
        raise ValueError(f"doubled clitic forms in the generated list: {doubled}")
    return words


def dawg_path(dict_dir: str = DICT_DIR, source: str = "strict") -> str:
    """Where the DAWG for a source lives."""
    return os.path.join(dict_dir, _DAWG_NAMES[source])


def _save_dawg(words: Iterable[str], out: str) -> int:
    dawg = Dawg.build(iter(sorted(words)))
    dawg.save(out)
    return len(dawg)


def build_dawg(dict_dir: str = DICT_DIR, source: str = "strict", clitics: bool = False) -> str:
    """Collect the words of a source, build the DAWG and save it. Returns its path."""
    t0 = time.monotonic()
    if source == "strict":
        words = unmunch_strict_dictionary(dict_dir)
    elif source == "generated":
        blocked = _load_blocked()
        forms = os.path.join(dict_dir, "generated_forms.txt")
        words = read_generated_forms(forms, clitics, blocked)
        attested = os.path.join(dict_dir, "attested_forms.txt")
        if os.path.exists(attested):
            before = len(words)
            words |= read_generated_forms(attested, clitics, blocked)
            logger.info("Attested compounds add %d words", len(words) - before)
        else:
            logger.info("No %s: the list holds the fs_lex forms only", attested)
        words |= {word for word in _load_clitic_words() if is_playable(word, blocked)}
    else:
        raise ValueError(f"unknown DAWG source {source!r}; expected one of {SOURCES}")
    t1 = time.monotonic()
    out = dawg_path(dict_dir, source)
    nodes = _save_dawg(words, out)
    logger.info(
        "DAWG built from %s: %d words -> %d nodes, %.1f MB, read %.0fs + build %.0fs",
        source,
        len(words),
        nodes,
        os.path.getsize(out) / 1e6,
        t1 - t0,
        time.monotonic() - t1,
    )
    return out


def dawg_stale(dict_dir: str = DICT_DIR, source: str = "strict") -> bool:
    """Whether the DAWG is missing or older than its inputs."""
    out = dawg_path(dict_dir, source)
    if not os.path.exists(out):
        return True
    built = os.path.getmtime(out)
    if source == "strict":
        inputs = [
            os.path.join(dict_dir, STRICT_BASE + ".dic"),
            os.path.join(dict_dir, STRICT_BASE + ".aff"),
        ]
    else:
        inputs = [
            os.path.join(dict_dir, "generated_forms.txt"),
            os.path.join(dict_dir, "generated_no_clitic.txt"),
            os.path.join(dict_dir, "attested_forms.txt"),
            CLITIC_WORDS_FILE,
            os.path.join(os.path.dirname(os.path.abspath(__file__)), "word_forms.py"),
        ]
    sources = inputs + [BLOCKED_FILE, os.path.abspath(__file__)]
    return any(os.path.exists(s) and os.path.getmtime(s) > built for s in sources)


def _parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build a move-generation DAWG.")
    parser.add_argument("--source", choices=SOURCES, default="strict")
    parser.add_argument(
        "--clitics",
        action="store_true",
        help="generated source only: add the -gi/-ki forms",
    )
    return parser.parse_args(argv)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s - %(message)s")
    args = _parse_args()
    build_dawg(source=args.source, clitics=args.clitics)
