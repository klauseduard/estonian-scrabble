"""Write down the cases of every declined form in the generated word list.

The word list itself (tools/build_wordlist.py, tools/attested_compounds.py)
says only what a word is. This tool goes through the same three sources and
keeps the code under which Vabamorf synthesised each form, so that the case
game knows that "majaga" is a comitative:

1. the nominals of fs_lex, the guessed paradigms with the same check;
2. the words of data/model_words.txt, with the cases of their model;
3. the attested compounds of corpus/etwiki/lemmas.tsv. A form there that the
   synthesis of the lemma does not explain comes from the paradigm of its last
   part, so Vabamorf's analyser reads it. The analyser knows nothing better
   about these compounds than the synthesis, so it is only asked for the rest.

The word list stays the only authority on what a word is: the index holds no
form that the list lacks. A word without a case is still a word.

Writes dict/cases.marshal and dict/cases.json (provenance and counts). Needs
EstNLTK, like the word list:

    uv run --python 3.12 --isolated --no-dev --with estnltk==1.7.5 \\
        python -m tools.build_cases [--lemmas corpus/etwiki/lemmas.tsv]
"""

import argparse
import collections
import json
import logging
import os
import time
from typing import Callable, Dict, Iterable, List, Optional, Set, Tuple

from game.cases import CASE_FILE, CASES, CaseIndex
from game.dawg import Dawg
from tools.attested_compounds import LEMMAS_FILE, exported, read_lemmas, read_names
from tools.attested_compounds import read_reviewed_derivations as read_reviewed
from tools.build_dawg import GENERATED_FORMS_FILE, _read_lines, dawg_path
from tools.build_wordlist import (
    FS_LEX_COMMIT,
    NOMINAL_CODES,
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

FormCases = Dict[str, Set[str]]
# The parts of speech that decline: nouns, adjectives, numerals and pronouns
_DECLINED = frozenset("SACUNOP")

# From a check by hand against Vabamorf 1.7.5; the build stops when one differs
KNOWN_CASES = {
    "maja": ("n", "g", "p"),
    "majaga": ("kom",),
    "sõda": ("n", "p"),
    "sõja": ("g",),
    "jõkke": ("ill",),
    "koera": ("g", "p", "ill"),
    "toas": ("in",),
    "laubale": ("all",),
    "lugema": (),
}


def _case_of(code: str) -> str:
    """The case of a synthesis code. The short illative (jõkke) is an illative."""
    return "ill" if code == "adt" else code.split()[1]


def _forms_by_case(lemma: str, synthesize: Synthesize) -> FormCases:
    """The forms of the lemma for each case, singular and plural together."""
    forms: FormCases = collections.defaultdict(set)
    for code in NOMINAL_CODES:
        forms[_case_of(code)].update(synthesize(lemma, code, ""))
    return forms


def _guess_is_confirmed(entry: Entry, guess: Synthesize) -> bool:
    """The check that tools/build_wordlist.py makes before it takes a guessed paradigm."""
    expected = entry.expected_forms()
    return expected is not None and all(
        form in guess(entry.lemma, code, "") for code, form in expected.items()
    )


def _add(cases: FormCases, forms: FormCases) -> None:
    for case, its_forms in forms.items():
        for form in its_forms:
            cases[form].add(case)


def cases_of_entries(
    entries: Iterable[Entry], synthesize: Synthesize, guess: Synthesize
) -> FormCases:
    """The cases of every form of the nominal entries of fs_lex."""
    cases: FormCases = collections.defaultdict(set)
    for entry in entries:
        if entry.kind is not Kind.NOMINAL:
            continue
        forms = _forms_by_case(entry.lemma, synthesize)
        if not set().union(*forms.values()) - {entry.lemma} and _guess_is_confirmed(entry, guess):
            forms = _forms_by_case(entry.lemma, guess)
        _add(cases, forms)
    return dict(cases)


def cases_of_models(
    model_words: Iterable[Tuple[str, Optional[str]]], synthesize: Synthesize
) -> FormCases:
    """The cases of the words that inflect like a model (laubale like kaubale)."""
    cases: FormCases = collections.defaultdict(set)
    for word, model in model_words:
        if model is None:
            continue
        by_case = _forms_by_case(model, synthesize)
        _add(cases, {case: clone_paradigm(word, model, its) for case, its in by_case.items()})
    return dict(cases)


Analyse = Callable[[List[str]], List[dict]]


def cases_of_attested(
    lemmas: Iterable, synthesize: Synthesize, analyse: Analyse
) -> Tuple[FormCases, int]:
    """The cases of the attested compounds, and how many forms the analyser had to read."""
    cases: FormCases = collections.defaultdict(set)
    rest: Set[str] = set()
    for lemma in lemmas:
        if lemma.pos == "V":
            continue
        its: FormCases = collections.defaultdict(set)
        _add(its, _forms_by_case(lemma.lemma, synthesize))
        for form in lemma.forms:
            if form in its:
                cases[form] |= its[form]
            else:
                rest.add(form)
    words = sorted(rest)
    for word, result in zip(words, analyse(words)):
        for analysis in result["analysis"]:
            code = analysis["form"]
            if analysis["partofspeech"] in _DECLINED and code in NOMINAL_CODES:
                cases[word].add(_case_of(code))
    return dict(cases), len(rest)


def check_known_cases(cases: FormCases, known: Dict[str, Tuple[str, ...]] = KNOWN_CASES) -> None:
    """Fail when a form that somebody checked by hand has other cases in the result."""
    wrong = {
        form: sorted(cases.get(form, ()))
        for form, expected in known.items()
        if set(cases.get(form, ())) != set(expected)
    }
    if wrong:
        raise BuildError(f"known forms with other cases: {wrong}")


def build_cases(lemmas_path: str = LEMMAS_FILE, out: str = CASE_FILE) -> str:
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
    attested, _meta = read_lemmas(lemmas_path)
    chosen = exported(
        attested, _read_lines(GENERATED_FORMS_FILE), names=read_names(), reviewed=read_reviewed()
    )
    from_lemmas, analysed = cases_of_attested(chosen, synthesize, analyse)

    words = Dawg.load(dawg_path(source="generated"))
    cases: FormCases = collections.defaultdict(set)
    for source in (
        cases_of_entries(entries, synthesize, guess),
        cases_of_models(read_model_words(), synthesize),
        from_lemmas,
    ):
        for form, its in source.items():
            if words.is_word(form):
                cases[form] |= its
    check_known_cases(cases)

    index = CaseIndex.build(cases)
    index.save(out)
    metadata = {
        "source": "Vabamorf (LGPL) through EstNLTK, from the lemmas of the generated word list",
        "fs_lex_commit": FS_LEX_COMMIT,
        "estnltk_version": estnltk_version,
        "forms": len(cases),
        "forms_read_by_the_analyser": analysed,
        "forms_of_each_case": {case: sum(case in its for its in cases.values()) for case in CASES},
    }
    with open(os.path.splitext(out)[0] + ".json", "w", encoding="utf-8") as f:
        json.dump(metadata, f, indent=2, ensure_ascii=False)
        f.write("\n")
    logger.info(
        "Wrote the cases of %d forms, %d nodes, %.1f MB, to %s in %.0f s",
        len(cases),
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
    build_cases(parser.parse_args().lemmas)
