"""Find the compounds that Estonian texts use but Vabamorf's lexicon lacks.

The generated lexicon (tools/build_wordlist.py) holds only the compounds that
fs_lex lists, so it rejects real ones such as autokaupmees or betoonsein.
Morphology cannot add them safely: Vabamorf's analyser splits an invented
eendteder as readily as a real raudtee. What separates the two is use, so this
tool admits a compound only when a corpus attests it.

Four stages. The first two cache their results in corpus/etwiki/, so the
later ones can be rerun alone:

1. ``count``: stream the Estonian Wikipedia dump and count, for each
   lowercase word, the articles that use it (tools/measure_lexicons.py's
   capitalisation rule keeps proper nouns out). Writes types.tsv.
2. ``analyse`` (needs EstNLTK): run Vabamorf on the words that the generated
   list lacks, keep the compounds and derivations whose lemma is unambiguous,
   and inflect each lemma. Writes lemmas.tsv.
3. ``measure``: for several thresholds, measure what the attested lemmas add,
   on the Tartu corpus and against the review verdicts that the sheets in
   measurements/ already hold. Writes measurements/attested.md and a review
   sheet of attested lemmas.
4. ``export``: write the forms of the compounds attested in at least 3
   articles to dict/attested_forms.txt, which tools/build_dawg.py adds to
   the generated list.

    uv run --python 3.12 --isolated python -m tools.attested_compounds count DUMP
    uv run --python 3.12 --isolated --no-dev --with estnltk==1.7.5 \\
        python -m tools.attested_compounds analyse
    uv run --python 3.12 --isolated python -m tools.attested_compounds measure \\
        --corpus corpus/ilu --corpus corpus/aja
    uv run --python 3.12 --isolated python -m tools.attested_compounds export
"""

import argparse
import bz2
import collections
import json
import logging
import multiprocessing
import os
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Dict, Iterable, Iterator, List, Optional, Sequence, Set, Tuple

from tools.build_dawg import (
    ATTESTED_FORMS_FILE,
    GENERATED_FORMS_FILE,
    GENERATED_NO_CLITIC_FILE,
    _load_blocked,
    read_generated_forms,
    unmunch_strict_dictionary,
)
from tools.build_wordlist import NOMINAL_CODES, VERB_CODES
from tools.measure_lexicons import (
    OUT_DIR,
    SEED,
    Validators,
    _load_player,
    describe_share,
    read_corpus,
    read_sheet,
    sample,
    verdict_share,
    write_sheet,
)
from tools.word_forms import WORD_RE, is_playable, with_clitic

logger = logging.getLogger(__name__)

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK_DIR = os.path.join(_REPO_ROOT, "corpus", "etwiki")
TYPES_FILE = os.path.join(WORK_DIR, "types.tsv")
LEMMAS_FILE = os.path.join(WORK_DIR, "lemmas.tsv")
THRESHOLDS = (2, 3, 5)
SHEET_THRESHOLD = 3
# What the served list admits: the threshold and kind that the review of
# measurements/attested_compounds.csv measured (98.9% words). Derivations
# were never reviewed, so they stay out.
EXPORT_THRESHOLD = SHEET_THRESHOLD
EXPORT_KINDS = frozenset({"compound"})
SHEET_SIZE = 100
# Article-count bands for the precision split in the report.
ARTICLE_BANDS = ((3, 4), (5, 9), (10, 10**9))
SHEET_NAME = "attested_compounds"

# -- stage 1: count ------------------------------------------------------------

# As in tools/measure_lexicons.py, except the hyphen: in raw text it joins
# Lõuna-Ameerika, where the capital after it marks a name, not a sentence.
_SENTENCE_OPENERS = frozenset('.!?…:;"«»„“”–—()')
_TOKEN_RE = re.compile(r"\w+|[^\w\s]")

_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
_REF_RE = re.compile(r"<ref[^>/]*/>|<ref[^>]*>.*?</ref>", re.S | re.I)
_INNER_TEMPLATE_RE = re.compile(r"\{\{[^{}]*\}\}")
# Files and categories are not prose, and file captions nest further links.
_FILE_LINK_RE = re.compile(
    r"\[\[(?:fail|pilt|file|image|kategooria|category):[^\[\]]*(?:\[\[[^\]]*\]\][^\[\]]*)*\]\]",
    re.I,
)
_PIPED_LINK_RE = re.compile(r"\[\[[^\[\]|]*\|([^\[\]]*)\]\]")
_LINK_RE = re.compile(r"\[\[([^\[\]]*)\]\]")
_EXTERNAL_LINK_RE = re.compile(r"\[(?:https?:)?//\S+\s*([^\]]*)\]")
_URL_RE = re.compile(r"https?://\S+")
_TAG_RE = re.compile(r"<[^>]+>")
_EMPHASIS_RE = re.compile(r"'{2,}")


def strip_markup(wikitext: str) -> List[str]:
    """The prose paragraphs of an article, roughly: templates, tables, files dropped.

    Rough is enough here. A fragment of markup that survives yields a token
    the lexicon check rejects or a one-off type that no threshold admits.
    """
    text = _COMMENT_RE.sub("", wikitext)
    text = _REF_RE.sub("", text)
    for _ in range(10):  # templates nest; strip from the inside out
        text, n = _INNER_TEMPLATE_RE.subn("", text)
        if not n:
            break
    text = _FILE_LINK_RE.sub("", text)
    text = _PIPED_LINK_RE.sub(r"\1", text)
    text = _LINK_RE.sub(r"\1", text)
    text = _EXTERNAL_LINK_RE.sub(r"\1", text)
    text = _URL_RE.sub("", text)
    text = _TAG_RE.sub("", text)
    text = _EMPHASIS_RE.sub("", text)
    paragraphs = []
    for line in text.split("\n"):
        line = line.strip()
        if not line or line[0] in "{|!}":  # table rows and leftover braces
            continue
        paragraphs.append(line.lstrip("*#:;=").rstrip("=").strip())
    return [p for p in paragraphs if p]


def document_words(paragraphs: Iterable[str]) -> Tuple[Set[str], Set[str]]:
    """The playable words of one document: (written lowercase, capitalised at a sentence start).

    A capitalised word inside a sentence is skipped as a likely proper noun,
    as in tools/measure_lexicons.tokenize. A sentence-initial one is kept
    apart, because it counts only where the corpus also writes it lowercase.
    """
    lowercase: Set[str] = set()
    initial: Set[str] = set()
    for paragraph in paragraphs:
        previous = None
        for token in _TOKEN_RE.findall(paragraph):
            sentence_start = previous is None or previous in _SENTENCE_OPENERS
            previous = token
            capitalised = token[0].isupper()
            if capitalised and not sentence_start:
                continue
            word = token.lower()
            if WORD_RE.fullmatch(word) and is_playable(word, frozenset()):
                (initial if capitalised else lowercase).add(word)
    return lowercase, initial


def _article_texts(dump_path: str) -> Iterator[str]:
    """The wikitext of every article (namespace 0, not a redirect) in a dump."""
    with bz2.open(dump_path, "rb") as f:
        ns = redirect = None
        for _event, elem in ET.iterparse(f, events=("end",)):
            tag = elem.tag.rsplit("}", 1)[-1]
            if tag == "ns":
                ns = elem.text
            elif tag == "redirect":
                redirect = True
            elif tag == "text":
                if ns == "0" and not redirect and elem.text:
                    yield elem.text
            elif tag == "page":
                ns = redirect = None
                elem.clear()


def _words_of(wikitext: str) -> Tuple[Set[str], Set[str]]:
    return document_words(strip_markup(wikitext))


def count_types(dump_path: str, out_path: str = TYPES_FILE) -> str:
    """Count the articles that use each word. Writes word, articles."""
    t0 = time.monotonic()
    docs: collections.Counter = collections.Counter()
    seen_lowercase: Set[str] = set()
    articles = 0
    with multiprocessing.Pool() as pool:
        for lowercase, initial in pool.imap_unordered(
            _words_of, _article_texts(dump_path), chunksize=64
        ):
            articles += 1
            seen_lowercase |= lowercase
            docs.update(lowercase | initial)
            if articles % 50000 == 0:
                logger.info("%d articles, %d types", articles, len(docs))
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    kept = {w: n for w, n in docs.items() if w in seen_lowercase}
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(f"# {os.path.basename(dump_path)}\t{articles} articles\n")
        for word in sorted(kept):
            f.write(f"{word}\t{kept[word]}\n")
    logger.info(
        "Counted %d types in %d articles in %.0f s", len(kept), articles, time.monotonic() - t0
    )
    return out_path


def read_types(path: str = TYPES_FILE) -> Tuple[Dict[str, int], str]:
    """The article count of each word, and the header naming the dump."""
    counts: Dict[str, int] = {}
    with open(path, encoding="utf-8") as f:
        header = f.readline().lstrip("# ").strip()
        for line in f:
            word, n = line.rstrip("\n").split("\t")
            counts[word] = int(n)
    return counts, header


# -- stage 2: analyse ----------------------------------------------------------


@dataclass
class Lemma:
    lemma: str
    kind: str  # "compound" (a "_" seam) or "derivation" (an "=" suffix only)
    pos: str
    attested: Dict[str, int]  # attested form -> articles
    forms: Set[str]  # the generated paradigm, attested forms included

    @property
    def max_articles(self) -> int:
        return max(self.attested.values())


# Proper nouns, abbreviations and foreign words, whose paradigms are no words.
_EXCLUDED_POS = frozenset("HYT")


def choose_lemma(analyses: Sequence[dict]) -> Optional[Tuple[str, str, str]]:
    """The one lemma of a word's analyses, or None when there is none or several.

    A word whose analyses disagree on the lemma (valimisaasta: valimis_aasta
    or valimi_saast) would bring in the paradigm of a lemma that nobody
    uses, so such words are dropped and counted instead.
    """
    lemmas = {(a["lemma"], a["partofspeech"]) for a in analyses}
    lemma_names = {lemma for lemma, _pos in lemmas}
    if len(lemma_names) != 1:
        return None
    (lemma, pos), *_ = sorted(lemmas)
    if any(p in _EXCLUDED_POS for _lemma, p in lemmas):
        return None
    roots = {a["root"] for a in analyses}
    if any("_" in r for r in roots):
        kind = "compound"
    elif any("=" in r for r in roots):
        kind = "derivation"
    else:
        return None  # a plain word: the generated list covers its lemma or rejects it
    return lemma, pos, kind


def analyse(types_path: str = TYPES_FILE, out_path: str = LEMMAS_FILE) -> str:
    """Analyse the words the generated list lacks and inflect their lemmas."""
    from estnltk.vabamorf.morf import Vabamorf, synthesize

    t0 = time.monotonic()
    counts, header = read_types(types_path)
    blocked = _load_blocked()
    generated = read_generated_forms(
        GENERATED_FORMS_FILE, clitics=True, blocked=blocked, no_clitic_path=GENERATED_NO_CLITIC_FILE
    )
    candidates = sorted(w for w in counts if w not in generated)
    logger.info("%d of %d types are not in the generated list", len(candidates), len(counts))

    vm = Vabamorf.instance()
    lemmas: Dict[str, Lemma] = {}
    reasons: collections.Counter = collections.Counter()
    batch = 5000
    for start in range(0, len(candidates), batch):
        words = candidates[start : start + batch]
        results = vm.analyze(words, disambiguate=False, guess=False, propername=False)
        for word, result in zip(words, results):
            analyses = result["analysis"]
            if not analyses:
                reasons["unknown to Vabamorf"] += 1
                continue
            chosen = choose_lemma(analyses)
            if chosen is None:
                lemma_names = {a["lemma"] for a in analyses}
                reasons["ambiguous lemma" if len(lemma_names) > 1 else "plain or excluded"] += 1
                continue
            lemma, pos, kind = chosen
            reasons[kind] += 1
            entry = lemmas.setdefault(lemma, Lemma(lemma, kind, pos, {}, set()))
            entry.attested[word] = counts[word]
    logger.info("Analysed in %.0f s: %s", time.monotonic() - t0, dict(reasons))

    for entry in lemmas.values():
        codes = VERB_CODES if entry.pos == "V" else NOMINAL_CODES
        pos = "V" if entry.pos == "V" else ""
        for code in codes:
            entry.forms.update(synthesize(entry.lemma, code, pos, guess=False))
        entry.forms.add(entry.lemma)
        entry.forms = {f for f in entry.forms if is_playable(f, blocked)}

    with open(out_path, "w", encoding="utf-8") as f:
        meta = {"source": header, "analysis": dict(reasons), "lemmas": len(lemmas)}
        f.write("# " + json.dumps(meta, ensure_ascii=False) + "\n")
        for name in sorted(lemmas):
            e = lemmas[name]
            attested = ",".join(f"{w}:{n}" for w, n in sorted(e.attested.items()))
            f.write(f"{e.lemma}\t{e.kind}\t{e.pos}\t{attested}\t{','.join(sorted(e.forms))}\n")
    logger.info("Wrote %d lemmas in %.0f s", len(lemmas), time.monotonic() - t0)
    return out_path


def read_lemmas(path: str = LEMMAS_FILE) -> Tuple[List[Lemma], dict]:
    lemmas = []
    with open(path, encoding="utf-8") as f:
        meta = json.loads(f.readline().lstrip("# "))
        for line in f:
            lemma, kind, pos, attested, forms = line.rstrip("\n").split("\t")
            pairs = (item.rsplit(":", 1) for item in attested.split(","))
            lemmas.append(
                Lemma(
                    lemma,
                    kind,
                    pos,
                    {w: int(n) for w, n in pairs},
                    set(filter(None, forms.split(","))),
                )
            )
    return lemmas, meta


# -- stage 3: measure ----------------------------------------------------------


def admitted(lemmas: Iterable[Lemma], threshold: int, kinds: Set[str]) -> List[Lemma]:
    """The lemmas of the given kinds with a form attested in at least `threshold` articles."""
    return [e for e in lemmas if e.kind in kinds and e.max_articles >= threshold]


def forms_with_clitics(lemmas: Iterable[Lemma]) -> Set[str]:
    """The lemmas' forms plus their -gi/-ki forms that still fit on the board."""
    forms: Set[str] = set()
    for e in lemmas:
        for form in e.forms:
            forms.add(form)
            clitic = with_clitic(form)
            if is_playable(clitic, frozenset()):  # a 15-letter form has no room for -gi
                forms.add(clitic)
    return forms


def measure(corpus_folders: Sequence[str], encoding: str, out_dir: str = OUT_DIR) -> str:
    t0 = time.monotonic()
    lemmas, meta = read_lemmas()
    blocked = _load_blocked()
    generated = read_generated_forms(
        GENERATED_FORMS_FILE, clitics=True, blocked=blocked, no_clitic_path=GENERATED_NO_CLITIC_FILE
    )
    tartu, _files = read_corpus(corpus_folders, encoding)
    tokens = sum(tartu.values())
    rejected_sheet = read_sheet(os.path.join(out_dir, "corpus_rejected_by_generated.csv"))
    random_sheet = read_sheet(os.path.join(out_dir, "compound_random.csv"))

    lines = [
        "# Attested compounds",
        "",
        "Generated by `tools/attested_compounds.py`; do not edit by hand.",
        "",
        f"Source: {meta['source']}. Vabamorf's analysis of the Wikipedia words "
        f"that the generated list lacks: "
        + ", ".join(f"{k} {v:,}" for k, v in sorted(meta["analysis"].items()))
        + ".",
        "",
        "A lemma is admitted when one of its forms occurs in at least the threshold "
        "number of articles; its whole paradigm is then added. The Tartu corpus "
        "(held out: the lemmas come from Wikipedia only) measures what that adds.",
        "",
        "| lemmas admitted | threshold | lemmas | new forms | Tartu types | Tartu tokens "
        "| real words recovered (of 71) | non-words admitted (of 8) | unsure admitted (of 21) "
        "| invented pairs admitted (of 100) |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]

    def row(label: str, extra: Set[str], threshold: str, n_lemmas: int) -> None:
        accept = generated | extra
        types_ok = sum(1 for w in tartu if w in accept)
        tokens_ok = sum(n for w, n in tartu.items() if w in accept)
        by_verdict = collections.Counter(
            r["verdict"] or "empty" for r in rejected_sheet if r["form"] in extra
        )
        pairs = sum(1 for r in random_sheet if r["form"] in accept)
        lines.append(
            f"| {label} | {threshold} | {n_lemmas:,} | {len(extra - generated):,} "
            f"| {types_ok / len(tartu):.1%} | {tokens_ok / tokens:.2%} "
            f"| {by_verdict['word']} | {by_verdict['non-word']} | {by_verdict['unsure']} "
            f"| {pairs} |"
        )

    row("none (generated list)", set(), "–", 0)
    for kinds, label in (
        ({"compound"}, "compounds"),
        ({"compound", "derivation"}, "compounds and derivations"),
    ):
        for threshold in THRESHOLDS:
            chosen = admitted(lemmas, threshold, kinds)
            row(label, forms_with_clitics(chosen), str(threshold), len(chosen))
    lines.append("")

    # Which real words stay out, so the reader sees why.
    chosen = admitted(lemmas, SHEET_THRESHOLD, {"compound", "derivation"})
    extra = forms_with_clitics(chosen)
    missed = [
        r["form"] for r in rejected_sheet if r["verdict"] == "word" and r["form"] not in extra
    ]
    lines += [
        f"Real words from `corpus_rejected_by_generated.csv` still rejected at threshold "
        f"{SHEET_THRESHOLD} with derivations: {len(missed)}.",
        "",
        ", ".join(sorted(missed)),
        "",
    ]

    # A review sheet of the compound lemmas that the list would admit beyond
    # fs_lex, in the columns of the other sheets so the review page shows it.
    compounds = [e.lemma for e in admitted(lemmas, SHEET_THRESHOLD, {"compound"})]
    picked = sample(compounds, SHEET_SIZE, SHEET_NAME)
    by_name = {e.lemma: e for e in lemmas}
    logger.info("Checking the sample against both Hunspell lists (~20 s)...")
    v = Validators(_load_player(blocked), unmunch_strict_dictionary(), generated, set())
    sheet_path = os.path.join(out_dir, f"{SHEET_NAME}.csv")
    write_sheet(sheet_path, [v.row(name, by_name[name].max_articles) for name in picked])
    lines += [
        "## Review sheet",
        "",
        f"`{SHEET_NAME}.csv`: {len(picked)} compound lemmas admitted at threshold "
        f"{SHEET_THRESHOLD}, sampled with seed {SEED}. The frequency column holds the "
        f"number of articles that use the best-attested form. Verdicts: "
        f"{describe_share(verdict_share(read_sheet(sheet_path)))}.",
        "",
    ]
    # The threshold decision needs the precision near it, not only overall.
    reviewed = read_sheet(sheet_path)
    lines += ["| Articles | Rows | Verdicts |", "|---|---|---|"]
    for low, high in ARTICLE_BANDS:
        band = [r for r in reviewed if low <= int(r["frequency"]) <= high]
        label = f"{low}–{high}" if high < 10**9 else f"{low} or more"
        lines.append(f"| {label} | {len(band)} | {describe_share(verdict_share(band))} |")
    lines += [
        "",
        f"Took {time.monotonic() - t0:.0f} s.",
    ]
    path = os.path.join(out_dir, "attested.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return path


# -- stage 4: export -----------------------------------------------------------


def export(out_path: str = ATTESTED_FORMS_FILE) -> str:
    """Write the forms of the admitted lemmas for tools/build_dawg.py, with provenance.

    The forms go without clitics, as in generated_forms.txt: the DAWG build
    adds -gi/-ki to both files under the same rules.
    """
    lemmas, meta = read_lemmas()
    chosen = admitted(lemmas, EXPORT_THRESHOLD, set(EXPORT_KINDS))
    forms = sorted({form for e in chosen for form in e.forms})
    with open(out_path, "w", encoding="utf-8") as f:
        f.writelines(form + "\n" for form in forms)
    metadata = {
        "source": meta["source"],
        "threshold_articles": EXPORT_THRESHOLD,
        "kinds": sorted(EXPORT_KINDS),
        "lemmas": len(chosen),
        "forms": len(forms),
        "clitics": False,
    }
    with open(os.path.splitext(out_path)[0] + ".json", "w", encoding="utf-8") as f:
        json.dump(metadata, f, indent=2, ensure_ascii=False)
        f.write("\n")
    logger.info("Wrote %d forms of %d lemmas to %s", len(forms), len(chosen), out_path)
    return out_path


def main(argv=None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s - %(message)s")
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="stage", required=True)
    p_count = sub.add_parser("count", help="count the articles that use each word")
    p_count.add_argument("dump", help="etwiki-*-pages-articles.xml.bz2")
    sub.add_parser("analyse", help="analyse and inflect the candidate lemmas (needs EstNLTK)")
    p_measure = sub.add_parser("measure", help="measure the attested lemmas")
    p_measure.add_argument("--corpus", action="append", required=True)
    p_measure.add_argument("--encoding", default="utf-8")
    sub.add_parser("export", help="write the admitted forms to dict/ for the DAWG build")
    args = parser.parse_args(argv)
    if args.stage == "count":
        print(count_types(args.dump))
    elif args.stage == "analyse":
        print(analyse())
    elif args.stage == "measure":
        print(measure(args.corpus, args.encoding))
    else:
        print(export())


if __name__ == "__main__":
    main()
