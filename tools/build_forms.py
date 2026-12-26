"""Write down of which words every form in the generated word list can be a form.

The word list itself (tools/build_wordlist.py, tools/attested_compounds.py)
says only what a word is. This tool goes through the same sources and keeps
the lemma and the code under which Vabamorf synthesised each form, so that the
game can tell that "majaga" is the comitative of *maja*:

1. the entries of fs_lex, the guessed paradigms with the same check. Words that
   do not inflect are told by their part of speech;
2. the words of data/model_words.txt, with the forms of their model;
3. the attested compounds of corpus/etwiki/lemmas.tsv. A form there that the
   synthesis of the lemma does not explain comes from the paradigm of its last
   part, so Vabamorf's analyser reads it. The analyser knows nothing better
   about these compounds than the synthesis, so it is only asked for the rest.

The word list stays the only authority on what a word is: the index holds no
form that the list lacks. A word without a reading is still a word.

Writes dict/forms.marshal and dict/forms.json (provenance and counts). Needs
EstNLTK, like the word list:

    uv run --python 3.12 --isolated --no-dev --with estnltk==1.7.5 \\
        python -m tools.build_forms [--lemmas corpus/etwiki/lemmas.tsv]
"""

import argparse
import collections
import json
import logging
import os
import time
from typing import AbstractSet, Callable, Dict, Iterable, List, Optional, Set, Tuple

from game.dawg import Dawg
from game.forms import (
    CASES,
    FORMS_FILE,
    NOMINAL_CODES,
    VERB_CODES,
    WORD_CLASSES,
    FormIndex,
    Reading,
    case_of,
)
from tools.attested_compounds import LEMMAS_FILE, exported, read_lemmas, read_names
from tools.attested_compounds import read_reviewed_derivations as read_reviewed
from tools.build_dawg import GENERATED_FORMS_FILE, _read_lines, dawg_path
from tools.build_wordlist import (
    FS_LEX_COMMIT,
    BuildError,
    Synthesize,
    _load_names,
    clone_paradigm,
    fetch_fs_lex,
    parse_fs_lex,
    read_model_words,
    without_names,
)
from tools.fs_lex import Entry, Kind

logger = logging.getLogger(__name__)

Readings = Dict[str, Set[Reading]]
# The parts of speech that decline: nouns, adjectives, numerals and pronouns
_DECLINED = frozenset("SACUNOP")

# From a check by hand against Vabamorf 1.7.5; the build stops when one differs
KNOWN_READINGS = {
    "maja": {("maja", "sg n"), ("maja", "sg g"), ("maja", "sg p")},
    "majaga": {("maja", "sg kom")},
    "sõda": {("sõda", "sg n"), ("sõda", "sg p")},
    "sõja": {("sõda", "sg g")},
    "jõkke": {("jõgi", "adt")},
    "toas": {("tuba", "sg in"), ("toas", "D")},
    "laubale": {("laup", "sg all")},
    "väil": {("väil", "sg n"), ("väi", "sg ad")},
    "loeb": {("lugema", "b")},
    "lugema": {("lugema", "ma")},
    "ja": {("ja", "J")},
    "laup": {("laup", "sg n")},
    "ülihästi": {("ülihästi", "D")},
}


def _paradigm(lemma: str, codes: Iterable[str], synthesize: Synthesize) -> Dict[str, Set[str]]:
    """The forms of the lemma under each code. Nominals go without a part of speech,
    because a lemma tagged SA or AS has one paradigm (see tools/build_wordlist.py).

    A word that does not inflect (ülihästi) comes back under every code. That
    says nothing about its form, so the lemma is then left out."""
    pos = "V" if codes is VERB_CODES else ""
    paradigm = {code: set(synthesize(lemma, code, pos)) for code in codes}
    if all(lemma in forms for forms in paradigm.values()):
        return {code: forms - {lemma} for code, forms in paradigm.items()}
    return paradigm


def _guess_is_confirmed(entry: Entry, guess: Synthesize) -> bool:
    """The check that tools/build_wordlist.py makes before it takes a guessed paradigm."""
    expected = entry.expected_forms()
    pos = "V" if entry.kind is Kind.VERB else ""
    return expected is not None and all(
        form in guess(entry.lemma, code, pos) for code, form in expected.items()
    )


def _add(readings: Readings, lemma: str, paradigm: Dict[str, Set[str]]) -> None:
    for code, forms in paradigm.items():
        for form in forms:
            readings[form].add(Reading(lemma, code))


def of_entries(entries: Iterable[Entry], synthesize: Synthesize, guess: Synthesize) -> Readings:
    """The readings of every form of the entries of fs_lex.

    Forms that the lexicon lists in a table (iseendaga, kuulukse) get none,
    because the line does not say of which lemma they are.
    """
    readings: Readings = collections.defaultdict(set)
    for entry in entries:
        if entry.kind is Kind.FIXED:
            for letter in set(entry.pos) & set(WORD_CLASSES):
                readings[entry.lemma].add(Reading(entry.lemma, letter))
            continue
        codes = VERB_CODES if entry.kind is Kind.VERB else NOMINAL_CODES
        paradigm = _paradigm(entry.lemma, codes, synthesize)
        if not set().union(*paradigm.values()) - {entry.lemma}:
            if _guess_is_confirmed(entry, guess):
                paradigm = _paradigm(entry.lemma, codes, guess)
        _add(readings, entry.lemma, paradigm)
    return dict(readings)


def of_models(
    model_words: Iterable[Tuple[str, Optional[str]]],
    verbs: AbstractSet[str],
    synthesize: Synthesize,
) -> Readings:
    """The readings of the words that inflect like a model (laubale like kaubale)."""
    readings: Readings = collections.defaultdict(set)
    for word, model in model_words:
        if model is None:
            continue
        paradigm = _paradigm(model, VERB_CODES if model in verbs else NOMINAL_CODES, synthesize)
        cloned = {code: clone_paradigm(word, model, its) for code, its in paradigm.items() if its}
        _add(readings, word, cloned)
    return dict(readings)


Analyse = Callable[[List[str]], List[dict]]


def of_attested(lemmas: Iterable, synthesize: Synthesize, analyse: Analyse) -> Tuple[Readings, int]:
    """The readings of the attested compounds, and how many forms the analyser had to read."""
    readings: Readings = collections.defaultdict(set)
    rest: Set[str] = set()
    for lemma in lemmas:
        its: Readings = collections.defaultdict(set)
        codes = VERB_CODES if lemma.pos == "V" else NOMINAL_CODES
        _add(its, lemma.lemma, _paradigm(lemma.lemma, codes, synthesize))
        for form in lemma.forms:
            if form in its:
                readings[form] |= its[form]
            else:
                rest.add(form)
    words = sorted(rest)
    for word, result in zip(words, analyse(words)):
        for analysis in result["analysis"]:
            pos, code = analysis["partofspeech"], analysis["form"]
            if pos in _DECLINED and code in NOMINAL_CODES:
                readings[word].add(Reading(analysis["lemma"], code))
            elif pos in WORD_CLASSES and not code:
                readings[word].add(Reading(analysis["lemma"], pos))
    return dict(readings), len(rest)


def check_known_readings(readings: Readings, known: Dict[str, Set] = KNOWN_READINGS) -> None:
    """Fail when a form that somebody checked by hand has other readings in the result."""
    wrong = {
        form: sorted(readings.get(form, ()))
        for form, expected in known.items()
        if readings.get(form, set()) != expected
    }
    if wrong:
        raise BuildError(f"known forms with other readings: {wrong}")


def build_forms(lemmas_path: str = LEMMAS_FILE, out: str = FORMS_FILE) -> str:
    """Run the whole build. Returns the path of the index."""
    from estnltk import __version__ as estnltk_version
    from estnltk.vabamorf.morf import Vabamorf
    from estnltk.vabamorf.morf import synthesize as vabamorf_synthesize

    def synthesize(lemma: str, code: str, pos: str) -> List[str]:
        return vabamorf_synthesize(lemma, code, pos, guess=False)

    def guess(lemma: str, code: str, pos: str) -> List[str]:
        return vabamorf_synthesize(lemma, code, pos, guess=True)

    def analyse(words: List[str]) -> List[dict]:
        return Vabamorf.instance().analyze(words, disambiguate=False, guess=False, propername=False)

    t0 = time.monotonic()
    with open(fetch_fs_lex(), encoding="utf-8") as f:
        entries = without_names(parse_fs_lex(f), _load_names())
    verbs = {entry.lemma for entry in entries if entry.kind is Kind.VERB}
    attested, _meta = read_lemmas(lemmas_path)
    chosen = exported(
        attested, _read_lines(GENERATED_FORMS_FILE), names=read_names(), reviewed=read_reviewed()
    )
    from_lemmas, analysed = of_attested(chosen, synthesize, analyse)

    words = Dawg.load(dawg_path(source="generated"))
    readings: Readings = collections.defaultdict(set)
    for source in (
        of_entries(entries, synthesize, guess),
        of_models(read_model_words(), verbs, synthesize),
        from_lemmas,
    ):
        for form, its in source.items():
            if words.is_word(form):
                readings[form] |= its
    check_known_readings(readings)

    index = FormIndex.build(readings)
    index.save(out)
    nominal = [
        {case_of(r.code) for r in its if r.code in NOMINAL_CODES} for its in readings.values()
    ]
    metadata = {
        "source": "Vabamorf (LGPL) through EstNLTK, from the lemmas of the generated word list",
        "fs_lex_commit": FS_LEX_COMMIT,
        "estnltk_version": estnltk_version,
        "forms": len(readings),
        "readings": sum(map(len, readings.values())),
        "forms_of_several_words": sum(len({r.lemma for r in i}) > 1 for i in readings.values()),
        "forms_read_by_the_analyser": analysed,
        "forms_of_each_case": {case: sum(case in its for its in nominal) for case in CASES},
    }
    with open(os.path.splitext(out)[0] + ".json", "w", encoding="utf-8") as f:
        json.dump(metadata, f, indent=2, ensure_ascii=False)
        f.write("\n")
    logger.info(
        "Wrote %d readings of %d forms, %d nodes, %.1f MB, to %s in %.0f s",
        metadata["readings"],
        len(readings),
        len(index),
        os.path.getsize(out) / 1e6,
        out,
        time.monotonic() - t0,
    )
    return out


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s - %(message)s")
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--lemmas", default=LEMMAS_FILE, help="lemmas.tsv of attested_compounds")
    build_forms(parser.parse_args().lemmas)
