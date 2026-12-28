"""Find the compounds and regular nouns that Estonian texts use but Vabamorf's lexicon lacks.

The generated lexicon (tools/build_wordlist.py) holds only the compounds that
fs_lex lists, so it rejects real ones such as autokaupmees or betoonsein.
Morphology cannot add them safely: Vabamorf's analyser splits an invented
eendteder as readily as a real raudtee. What separates the two is use, so this
tool admits a compound only when a corpus attests it.

The lexicon also lacks many regular derivations, and one article is enough for
those whose base it holds: action nouns (tantsimine from tantsima), agent nouns
(kudeja from kudema), diminutives (lilleke from lill) and the degrees of
adjectives (jämedam, jämedaim, jämedamini from jäme).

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
   articles, and of the regular derivations attested at all, to
   dict/attested_forms.txt, which tools/build_dawg.py adds to the generated list.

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
from typing import (
    AbstractSet,
    Callable,
    Dict,
    Iterable,
    Iterator,
    List,
    Optional,
    Sequence,
    Set,
    Tuple,
)

from tools.build_dawg import (
    ATTESTED_FORMS_FILE,
    GENERATED_FORMS_FILE,
    GENERATED_NO_CLITIC_FILE,
    _load_blocked,
    _read_lines,
    read_generated_forms,
    unmunch_strict_dictionary,
)
from tools.build_wordlist import (
    FS_LEX_FILE,
    NAME_ATTRIBUTES_FILE,
    NOMINAL_CODES,
    REVIEWED_DERIVATIONS_FILE,
    VERB_CODES,
    _load_names,
    read_citation_words,
)
from tools.fs_lex import Entry, FsLexParseError, parse_line, proper_noun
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
from tools.word_forms import VOWELS, WORD_RE, is_playable, with_clitic

logger = logging.getLogger(__name__)

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK_DIR = os.path.join(_REPO_ROOT, "corpus", "etwiki")
TYPES_FILE = os.path.join(WORK_DIR, "types.tsv")
LEMMAS_FILE = os.path.join(WORK_DIR, "lemmas.tsv")
THRESHOLDS = (2, 3, 5)
SHEET_THRESHOLD = 3
# What the served list admits (see exported): the threshold that the review of
# measurements/attested_compounds.csv measured for compounds (98.9% words).
EXPORT_THRESHOLD = SHEET_THRESHOLD
SHEET_SIZE = 100
# Article-count bands for the precision split in the report.
ARTICLE_BANDS = ((3, 4), (5, 9), (10, 10**9))
SHEET_NAME = "attested_compounds"

# -- stage 1: count ------------------------------------------------------------

# As in tools/measure_lexicons.py, except the hyphen: in raw text it joins
# Lõuna-Ameerika, where the capital after it marks a name, not a sentence.
_SENTENCE_OPENERS = frozenset('.!?…:;"«»„“”–—()')
_TOKEN_RE = re.compile(r"\w+|[^\w\s]")
_HYPHENS = frozenset("-\u2010\u2011")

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
    """The playable words of one document: (surely words, words only with other evidence).

    A capitalised word inside a sentence is skipped as a likely proper noun,
    as in tools/measure_lexicons.tokenize. Two others are kept apart, because
    they count only where the corpus also writes the word lowercase and alone:

    - the word at the start of a sentence, which can be a name;
    - the part before a hyphen, which can be no word at all. No koldnokk
      exists, although koldnokk-soopart is a duck. The part after the hyphen
      is the noun itself, as in väike-kaldajooksik.
    """
    sure: Set[str] = set()
    unsure: Set[str] = set()
    for paragraph in paragraphs:
        previous = None
        for match in _TOKEN_RE.finditer(paragraph):
            token = match.group()
            sentence_start = previous is None or previous in _SENTENCE_OPENERS
            previous = token
            capitalised = token[0].isupper()
            if capitalised and not sentence_start:
                continue
            before_hyphen = paragraph[match.end() : match.end() + 1] in _HYPHENS
            word = token.lower()
            if WORD_RE.fullmatch(word) and is_playable(word, frozenset()):
                (unsure if capitalised or before_hyphen else sure).add(word)
    return sure, unsure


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
    seen: Set[str] = set()
    articles = 0
    with multiprocessing.Pool() as pool:
        for sure, unsure in pool.imap_unordered(_words_of, _article_texts(dump_path), chunksize=64):
            articles += 1
            seen |= sure
            docs.update(sure | unsure)
            if articles % 50000 == 0:
                logger.info("%d articles, %d types", articles, len(docs))
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    kept = {w: n for w, n in docs.items() if w in seen}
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


def has_citation_word(root: str, citation_words: AbstractSet[str]) -> bool:
    """Whether a part of a compound is a citation word, as in jazz_muusik."""
    return any(part.replace("=", "") in citation_words for part in root.split("_"))


def _without_clitic(form: str) -> str:
    """The form without a final -gi/-ki, or the form itself when it has none."""
    return form[:-2] if len(form) > 3 and with_clitic(form[:-2]) == form else form


def paradigm_from_head(
    root: str, attested: Set[str], synthesize: Callable[[str, str], List[str]]
) -> Optional[Set[str]]:
    """The paradigm of a compound, made from the paradigm of its last part.

    Vabamorf inflects tipp but returns nothing for lõunatipp, and it inflects
    esikaas as esik + aas although its analyser reads esi + kaas. The last part
    may have homonyms (tipp: tipu or tipi), so the attested forms choose: their
    genitive and partitive fix the stem vowel, and the forms that begin with
    the other vowel's stem are left out. Returns None when the last part does
    not explain the attested forms either.
    """
    first, _, head = root.rpartition("_")
    first = first.replace("_", "")
    own_forms = {form[len(first) :] for form in attested}
    forms = {head} | {f for code in NOMINAL_CODES for f in synthesize(head, code)}
    if not own_forms <= forms:
        return None
    stems = {f for code in ("sg g", "sg p") for f in synthesize(head, code) if f[-1] in VOWELS}
    vowels = {s[-1] for s in stems if any(f.startswith(s) for f in own_forms)}
    if vowels:
        own = tuple(s for s in stems if s[-1] in vowels)
        other = tuple(s for s in stems if s[-1] not in vowels)
        forms = {f for f in forms if f.startswith(own) or not f.startswith(other)}
    return {first + form for form in forms}


def merge_paradigms(lemma: str, old: Set[str], better: Set[str], attested: Set[str]) -> Set[str]:
    """Combine Vabamorf's paradigm of a compound with the one from its last part.

    When the corpus uses a form of the old paradigm, that paradigm is real and
    may hold parallel forms (linnapealike), so both stay. Otherwise it belongs
    to a word that nobody wrote (esikaasa, "of the hallway meadow") and goes.
    """
    return old | better if (attested & old) - {lemma} else better


def read_reviewed_derivations(path: str = REVIEWED_DERIVATIONS_FILE) -> Set[str]:
    """The derivations that a dictionary confirms; see the head of the file."""
    with open(path, encoding="utf-8") as f:
        return {line.strip() for line in f if line.strip() and not line.startswith("#")}


def read_names(
    fs_lex_path: str = FS_LEX_FILE, attributes_path: str = NAME_ATTRIBUTES_FILE
) -> Set[str]:
    """The names, in lowercase: the proper nouns of fs_lex, and the attributes that are names.

    The generated list leaves such attributes out (vahemere, indohiina). They
    then look like missing words, and Wikipedia attests them well.
    """
    with open(fs_lex_path, encoding="utf-8") as f:
        return {name for name in map(proper_noun, f) if name} | _load_names(attributes_path)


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
    names = read_names()
    citation_words = read_citation_words()
    lemmas: Dict[str, Lemma] = {}
    roots: Dict[str, str] = {}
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
            if any(has_citation_word(a["root"], citation_words) for a in analyses):
                reasons["citation word"] += 1
                continue
            reasons[kind] += 1
            entry = lemmas.setdefault(lemma, Lemma(lemma, kind, pos, {}, set()))
            entry.attested[word] = counts[word]
            if kind == "compound":
                roots[lemma] = min(a["root"] for a in analyses if "_" in a["root"])
    logger.info("Analysed in %.0f s: %s", time.monotonic() - t0, dict(reasons))

    from_head = []
    for entry in lemmas.values():
        codes = VERB_CODES if entry.pos == "V" else NOMINAL_CODES
        pos = "V" if entry.pos == "V" else ""
        for code in codes:
            entry.forms.update(synthesize(entry.lemma, code, pos, guess=False))
        entry.forms.add(entry.lemma)
        attested = {w if w in entry.forms else _without_clitic(w) for w in entry.attested}
        # Not for names: Vabamorf lists saksamaa as a word (the attribute in
        # "saksamaa vorst"), and Saksamaal must not follow it onto the board.
        if entry.lemma in roots and entry.lemma not in names and not attested <= entry.forms:
            better = paradigm_from_head(
                roots[entry.lemma], attested, lambda w, code: synthesize(w, code, "", guess=False)
            )
            if better is not None:
                entry.forms = merge_paradigms(entry.lemma, entry.forms, better, attested)
                from_head.append(entry.lemma)
        entry.forms = {f for f in entry.forms if is_playable(f, blocked)}

    logger.info("Paradigms from the last part: %s", ", ".join(sorted(from_head)))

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


def exported(
    lemmas: Iterable[Lemma],
    known_words: Set[str],
    threshold: int = EXPORT_THRESHOLD,
    names: AbstractSet[str] = frozenset(),
    reviewed: AbstractSet[str] = frozenset(),
    adjectives: AbstractSet[str] = frozenset(),
) -> List[Lemma]:
    """The lemmas that the served list admits: compounds and regular derivations.

    A compound needs *threshold* articles, because the analyser splits any
    invented word. A regular derivation of a word that the list holds needs one:
    the grammar forms it, so its only risk is a base that does not exist. With
    three articles, two out of three were missing, and players noticed (kudeja,
    lööja). Of the other derivations (-lik, -line, -us, ...) only the *reviewed*
    ones come in, whatever their count: a dictionary lists them. The *names*
    (Emajõgi, Kalevipoeg) stay out, because the counts do not tell them apart.
    """

    def fits(e: Lemma) -> bool:
        if e.lemma in reviewed:
            return True
        if e.kind == "compound":
            return e.max_articles >= threshold and e.lemma not in names
        return derivation_of(e, known_words, adjectives) is not None

    return [e for e in lemmas if fits(e)]


def served(
    lemmas: Iterable[Lemma], known_words: Set[str], adjectives: AbstractSet[str]
) -> List[Lemma]:
    """What the game serves; the word list and the index of forms must hold the same lemmas."""
    return exported(
        lemmas,
        known_words,
        names=read_names(),
        reviewed=read_reviewed_derivations(),
        adjectives=adjectives,
    )


def derivation_of(
    entry: Lemma, known_words: AbstractSet[str], adjectives: AbstractSet[str]
) -> Optional[str]:
    """The kind of a regular derivation whose base is known, or None for any other lemma."""
    lemma = entry.lemma
    if entry.pos == "S":
        if lemma.endswith("mine") and lemma[:-4] + "ma" in known_words:
            return "action noun"
        if lemma.endswith("ja") and lemma[:-2] + "ma" in known_words:
            return "agent noun"
        base = lemma.removesuffix("kene").removesuffix("ke")
        return "diminutive" if base != lemma and len(base) > 1 and base in known_words else None
    return "degree" if _is_degree(entry, adjectives) else None


def _is_degree(entry: Lemma, adjectives: AbstractSet[str]) -> bool:
    """Whether the lemma is a degree of an adjective, of which *adjectives* holds the stems.

    The comparative adds -m to the genitive (jämedam), and its adverb -mini
    (jämedamini). The short superlative changes the last vowel to -i- or -e-
    (jämedaim, tavalisim, põhjalikem). The stems keep out the Latin words that
    look alike, such as alpinum in the names of species.
    """
    lemma = entry.lemma
    if entry.pos == "C":
        return lemma.endswith("m") and lemma[:-1] in adjectives
    if entry.pos == "D":
        return lemma.endswith("mini") and lemma[:-4] in adjectives
    if entry.pos == "U":
        stem = lemma[:-2]
        return lemma.endswith(("im", "em")) and any(stem + v in adjectives for v in ("", *"aeiu"))
    return False


def adjectives_of(fs_lex_lines: Iterable[str]) -> Set[str]:
    """The principal parts of the adjectives: nominative, genitive and some more stems.

    The tag of an adjective holds an "A", also when it is a noun or a verb form
    too ("SA"). A pronoun (oma, "PA") and an adverb ("DA") have no degrees.
    """
    entries = (entry for line in fs_lex_lines for entry in _entries(line))
    return {p for e in entries if "A" in e.pos and e.pos[0] not in "PD" for p in e.parts}


def _entries(line: str) -> List[Entry]:
    """The entries of a line; the build of the word list reports the lines that nobody can read."""
    try:
        return parse_line(line)
    except FsLexParseError:
        return []


def read_adjectives() -> Set[str]:
    with open(FS_LEX_FILE, encoding="utf-8") as f:
        return adjectives_of(f)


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


def review_sample(admitted_lemmas: Sequence[str], sheet: Sequence[dict]) -> List[str]:
    """The lemmas for the review sheet: those on it already, or else a new sample.

    A changed list would give another random sample and drop the verdicts, but
    the lemmas on the sheet are still a random sample of nearly the same list.
    Delete the sheet to draw a new one.
    """
    if not sheet:
        return sample(admitted_lemmas, SHEET_SIZE, SHEET_NAME)
    still_admitted = set(admitted_lemmas)
    return [row["form"] for row in sheet if row["form"] in still_admitted]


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

    names = read_names()
    row("none (generated list)", set(), "–", 0)
    for kinds, label in (
        ({"compound"}, "compounds"),
        ({"compound", "derivation"}, "compounds and derivations"),
    ):
        for threshold in THRESHOLDS:
            chosen = admitted(lemmas, threshold, kinds)
            row(label, forms_with_clitics(chosen), str(threshold), len(chosen))
        if kinds == {"compound"}:
            for threshold in THRESHOLDS:
                chosen = exported(
                    lemmas,
                    generated,
                    threshold,
                    names,
                    read_reviewed_derivations(),
                    read_adjectives(),
                )
                label_mine = "compounds and regular derivations"
                row(label_mine, forms_with_clitics(chosen), str(threshold), len(chosen))
    served = f"compounds at {EXPORT_THRESHOLD}, and all regular derivations"
    lines += ["", f"The served list holds the {served}.", ""]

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
    sheet_path = os.path.join(out_dir, f"{SHEET_NAME}.csv")
    picked = review_sample(compounds, read_sheet(sheet_path))
    by_name = {e.lemma: e for e in lemmas}
    logger.info("Checking the sample against both Hunspell lists (~20 s)...")
    v = Validators(_load_player(blocked), unmunch_strict_dictionary(), generated, set())
    write_sheet(sheet_path, [v.row(name, by_name[name].max_articles) for name in picked])
    lines += [
        "## Review sheet",
        "",
        f"`{SHEET_NAME}.csv`: {len(picked)} compound lemmas admitted at threshold "
        f"{SHEET_THRESHOLD}, from a sample of {SHEET_SIZE} drawn with seed {SEED}. "
        f"The frequency column holds the number of articles that use the best-attested form. "
        f"Verdicts: {describe_share(verdict_share(read_sheet(sheet_path)))}.",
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
    known, adjectives = _read_lines(GENERATED_FORMS_FILE), read_adjectives()
    chosen = served(lemmas, known, adjectives)
    kinds = collections.Counter(
        "compound" if e.kind == "compound" else derivation_of(e, known, adjectives) or "reviewed"
        for e in chosen
    )
    forms = sorted({form for e in chosen for form in e.forms})
    with open(out_path, "w", encoding="utf-8") as f:
        f.writelines(form + "\n" for form in forms)
    metadata = {
        "source": meta["source"],
        "threshold_articles": EXPORT_THRESHOLD,
        "lemmas": dict(kinds),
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
