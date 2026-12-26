"""Measure the generated lexicon against the Hunspell dictionaries.

Three validators are compared:

- ``hunspell_player``: the patched et_EE dictionary with compounding, which
  validates human moves today (WordList);
- ``hunspell_strict``: the same entries without compounding, whose 10.7M
  forms the AI plays from (WordList.strict);
- ``generated``: every form that Vabamorf generates for the lemmas of fs_lex,
  plus clitic forms. ``generated_base`` is the same list without clitics,
  which the game uses since December 2026 (GeneratedWordList).

The tool writes into ``measurements/``:

- ``summary.md`` with the set comparison, the compound probe and the corpus
  coverage, and the share of real words in each reviewed sheet;
- one CSV sheet per category of disagreement, with rows drawn by a fixed
  seed. The ``verdict`` column (word, non-word, unsure) and the ``note``
  column are for a human reviewer; a rerun keeps them, matched by form.

Corpus files are any folder of .txt files, tokenised with one sentence per
line, as the Tartu corpus is. Words are lowercased; proper nouns are skipped
as far as capitalisation shows them (see ``tokenize``), because the lexicons
exclude proper nouns by design.

Usage:

    uv run --python 3.12 --isolated python -m tools.measure_lexicons \\
        --corpus corpus/ilu --corpus corpus/aja
"""

import argparse
import collections
import csv
import logging
import math
import os
import random
import time
from dataclasses import dataclass
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from tools.build_dawg import (
    GENERATED_FORMS_FILE,
    _load_blocked,
    read_generated_forms,
    unmunch_strict_dictionary,
)
from tools.fs_lex import FsLexParseError, Kind, parse_line
from tools.patch_dictionary import DICT_DIR, PATCHED_BASE
from tools.word_forms import WORD_RE, is_playable

logger = logging.getLogger(__name__)

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(_REPO_ROOT, "measurements")
FS_LEX_FILE = os.path.join(DICT_DIR, "fs_lex")

COLUMNS = (
    "form",
    "frequency",
    "hunspell_player",
    "hunspell_strict",
    "generated",
    "verdict",
    "note",
)
VERDICTS = ("word", "non-word", "unsure")
SEED = 20261128
SAMPLE_SIZE = 100
PROBE_SIZE = 1000
# Above this estimated duration, the player dictionary is asked about a
# sample of the generated-only forms instead of all of them.
PLAYER_CHECK_BUDGET_S = 600
PLAYER_CHECK_SAMPLE = 20000

# Tokens after which the next word starts a sentence or direct speech, so a
# capital letter there says nothing about a proper noun.
_SENTENCE_OPENERS = frozenset('.!?…:;"«»„“”–—-()')


# -- corpus ------------------------------------------------------------------


def tokenize(lines: Iterable[str]) -> collections.Counter:
    """Count the playable lowercase words of tokenised text, one sentence per line.

    A capitalised token in the middle of a sentence is skipped as a likely
    proper noun or acronym. At the start of a sentence a capital says
    nothing, so such a token counts only if the corpus also writes the word
    in lowercase somewhere; otherwise names like Jüri or Tallinnas, which
    mostly open sentences, would count as words that every lexicon rejects.
    """
    lowercase: collections.Counter = collections.Counter()
    initial: collections.Counter = collections.Counter()
    for line in lines:
        previous = None
        for token in line.split():
            sentence_start = previous is None or previous in _SENTENCE_OPENERS
            previous = token
            capitalised = token[0].isupper()
            if capitalised and not sentence_start:
                continue
            word = token.lower()
            if WORD_RE.fullmatch(word) and is_playable(word, frozenset()):
                (initial if capitalised else lowercase)[word] += 1
    for word, count in initial.items():
        if word in lowercase:
            lowercase[word] += count
    return lowercase


def _corpus_lines(files: Sequence[str], encoding: str) -> Iterable[str]:
    for path in files:
        try:
            with open(path, encoding=encoding) as f:
                yield from f
        except UnicodeDecodeError as e:
            # Dropping the bytes would bias coverage towards ASCII words.
            raise SystemExit(f"{path} is not valid {encoding}: {e}") from e


def read_corpus(folders: Sequence[str], encoding: str) -> Tuple[collections.Counter, List[str]]:
    """Tokenise every .txt file under the folders. Returns the counts and the files."""
    files: List[str] = []
    for folder in folders:
        for root, _dirs, names in os.walk(folder):
            for name in sorted(names):
                if name.endswith(".txt"):
                    files.append(os.path.join(root, name))
    if not files:
        raise SystemExit(f"no .txt files under {list(folders)}")
    return tokenize(_corpus_lines(files, encoding)), files


def coverage(counts: collections.Counter, accept: Callable[[str], bool]) -> Tuple[float, float]:
    """Share of word types and of word tokens that a validator accepts."""
    if not counts:
        return 0.0, 0.0
    accepted = [w for w in counts if accept(w)]
    types = len(accepted) / len(counts)
    tokens = sum(counts[w] for w in accepted) / sum(counts.values())
    return types, tokens


# -- sheets ------------------------------------------------------------------


def sample(items: Iterable[str], n: int, key: str, seed: int = SEED) -> List[str]:
    """A deterministic sample: the same items, seed and key give the same rows."""
    population = sorted(items)
    rng = random.Random(f"{seed}:{key}")
    if len(population) <= n:
        return population
    return sorted(rng.sample(population, n))


def read_sheet(path: str) -> List[Dict[str, str]]:
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def merge_verdicts(
    rows: List[Dict[str, str]], previous: List[Dict[str, str]]
) -> Tuple[List[Dict[str, str]], List[Dict[str, str]]]:
    """Carry verdicts and notes over from an earlier sheet, matched by form.

    Returns the merged rows and the reviewed earlier rows whose form is no
    longer in the sample, so the caller can keep that work elsewhere.
    """
    reviewed = {r["form"]: r for r in previous if r.get("verdict") or r.get("note")}
    forms = {r["form"] for r in rows}
    merged = []
    for row in rows:
        old = reviewed.get(row["form"])
        if old is not None:
            row = {**row, "verdict": old.get("verdict", ""), "note": old.get("note", "")}
        merged.append(row)
    dropped = [r for form, r in reviewed.items() if form not in forms]
    return merged, dropped


def write_sheet(path: str, rows: List[Dict[str, str]]) -> None:
    previous = read_sheet(path)
    merged, dropped = merge_verdicts(rows, previous)
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(merged)
    if dropped:
        kept = path.replace(".csv", ".dropped.csv")
        with open(kept, "a", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=COLUMNS)
            if f.tell() == 0:
                writer.writeheader()
            writer.writerows({c: r.get(c, "") for c in COLUMNS} for r in dropped)
        logger.warning(
            "%d reviewed rows left the sample of %s; kept in %s", len(dropped), path, kept
        )


def verdict_share(rows: List[Dict[str, str]]) -> Optional[Tuple[int, float, float, float]]:
    """Reviewed rows, share of real words among them, and its 95% Wilson interval.

    The Wilson interval, unlike p ± 1.96·sqrt(p(1-p)/n), stays honest at the
    edges: 0 words in 99 rows gives 0-3.7%, not a width of zero.
    """
    decided = [r["verdict"] for r in rows if r.get("verdict") in ("word", "non-word")]
    if not decided:
        return None
    n = len(decided)
    p = decided.count("word") / n
    z = 1.96
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return n, p, max(0.0, centre - half), min(1.0, centre + half)


def describe_share(share: Optional[Tuple[int, float, float, float]]) -> str:
    """verdict_share as summary text."""
    if share is None:
        return "not reviewed"
    n, p, low, high = share
    return f"{n} reviewed, {_pct(p)} words (95%: {_pct(low)}–{_pct(high)})"


# -- validators --------------------------------------------------------------


@dataclass
class Validators:
    player: Callable[[str], bool]
    strict: Set[str]
    generated: Set[str]
    generated_base: Set[str]

    def row(self, form: str, frequency: int = 0) -> Dict[str, str]:
        def yes(value: bool) -> str:
            return "yes" if value else "no"

        return {
            "form": form,
            "frequency": str(frequency),
            "hunspell_player": yes(self.player(form)),
            "hunspell_strict": yes(form in self.strict),
            "generated": yes(form in self.generated),
            "verdict": "",
            "note": "",
        }


def _load_player(blocked: Set[str]) -> Callable[[str], bool]:
    from spylls.hunspell import Dictionary

    dictionary = Dictionary.from_files(os.path.join(DICT_DIR, PATCHED_BASE))
    cache: Dict[str, bool] = {}

    def player(form: str) -> bool:
        if form not in cache:
            cache[form] = is_playable(form, blocked) and dictionary.lookup(form)
        return cache[form]

    return player


def _fs_lex_entries() -> list:
    entries = []
    with open(FS_LEX_FILE, encoding="utf-8") as f:
        for line in f:
            try:
                entries.extend(parse_line(line))
            except FsLexParseError:
                continue
    return entries


# -- report ------------------------------------------------------------------


def _pct(x: float) -> str:
    return f"{100 * x:.1f}%"


def _yes_count(rows: List[Dict[str, str]], column: str) -> int:
    return sum(r[column] == "yes" for r in rows)


class Report:
    """Collects the measurements and renders summary.md."""

    def __init__(self):
        self.lines: List[str] = []

    def add(self, *lines: str) -> None:
        self.lines.extend(lines)

    def table(self, header: Sequence[str], rows: Iterable[Sequence[object]]) -> None:
        self.add("| " + " | ".join(header) + " |", "|" + "---|" * len(header))
        for row in rows:
            self.add("| " + " | ".join(str(c) for c in row) + " |")
        self.add("")

    def text(self) -> str:
        return "\n".join(self.lines) + "\n"


def measure(corpus_folders: Sequence[str], encoding: str, out_dir: str = OUT_DIR) -> str:
    """Run every measurement, write the sheets and summary.md. Returns its path."""
    os.makedirs(out_dir, exist_ok=True)
    t0 = time.monotonic()
    blocked = _load_blocked()
    generated_base = read_generated_forms(GENERATED_FORMS_FILE, clitics=False, blocked=blocked)
    generated = read_generated_forms(GENERATED_FORMS_FILE, clitics=True, blocked=blocked)
    logger.info("Enumerating the strict Hunspell forms (~15 s)...")
    strict = unmunch_strict_dictionary()
    v = Validators(_load_player(blocked), strict, generated, generated_base)
    sheets: Dict[str, List[Dict[str, str]]] = {}

    report = Report()
    report.add(
        "# Lexicon measurements",
        "",
        "Generated by `tools/measure_lexicons.py`; do not edit by hand. "
        "Verdicts belong in the CSV sheets next to this file.",
        "",
        "## Set comparison with the strict Hunspell forms",
        "",
    )
    comparison = []
    for name, gen in (("generated", generated), ("generated_base", generated_base)):
        comparison.append(
            (
                name,
                f"{len(gen):,}",
                f"{len(gen & strict):,}",
                f"{len(gen - strict):,}",
                f"{len(strict - gen):,}",
            )
        )
    report.table(
        ("list", "forms", "in both", "only in the generated list", "only in strict Hunspell"),
        comparison,
    )
    report.add(f"The strict Hunspell list has {len(strict):,} forms.", "")

    generated_only = generated - strict
    strict_only = strict - generated
    clitic_only = generated - generated_base

    # How much of what the generated list adds does the player dictionary
    # accept already, through compounding?
    population = sorted(generated_only)
    t = time.monotonic()
    probe = population[:: max(1, len(population) // 500)][:500]
    for form in probe:
        v.player(form)
    per_lookup = (time.monotonic() - t) / max(1, len(probe))
    if per_lookup * len(population) > PLAYER_CHECK_BUDGET_S:
        checked = sample(population, PLAYER_CHECK_SAMPLE, "player-check")
        scope = f"a sample of {len(checked):,}"
    else:
        checked = population
        scope = f"all {len(checked):,}"
    accepted = sum(v.player(f) for f in checked)
    report.add(
        "## Generated-only forms in the player dictionary",
        "",
        f"Of {scope} forms that only the generated list holds, the player dictionary "
        f"accepts {accepted:,} ({_pct(accepted / max(1, len(checked)))}), mostly "
        "through compounding.",
        "",
    )

    sheets["generated_only"] = [v.row(f) for f in sample(generated_only, SAMPLE_SIZE, "gen")]
    sheets["strict_only"] = [v.row(f) for f in sample(strict_only, SAMPLE_SIZE, "strict")]
    sheets["clitic_forms"] = [v.row(f) for f in sample(clitic_only, SAMPLE_SIZE, "clitic")]

    # Compound probe: invented pairs of simple nouns, and real compounds.
    entries = _fs_lex_entries()
    nouns = sorted(
        {
            e.lemma
            for e in entries
            if e.pos == "S"
            and e.kind is Kind.NOMINAL
            and not e.compound
            and 3 <= len(e.lemma) <= 7
            and is_playable(e.lemma, blocked)
        }
    )
    rng = random.Random(f"{SEED}:pairs")
    pairs = sorted({rng.choice(nouns) + rng.choice(nouns) for _ in range(PROBE_SIZE)})
    real = sample(
        {e.lemma for e in entries if e.compound and is_playable(e.lemma, blocked)},
        PROBE_SIZE,
        "real-compounds",
    )
    probe_rows = {
        "compound_random": [v.row(f) for f in pairs],
        "compound_real": [v.row(f) for f in real],
    }
    report.add("## Compound probe", "")
    report.table(
        ("probe", "words", "hunspell_player", "hunspell_strict", "generated"),
        [
            (
                label,
                len(rows),
                _yes_count(rows, "hunspell_player"),
                _yes_count(rows, "hunspell_strict"),
                _yes_count(rows, "generated"),
            )
            for label, rows in (
                ("random pairs of simple nouns", probe_rows["compound_random"]),
                ("compound lemmas listed in fs_lex", probe_rows["compound_real"]),
            )
        ],
    )
    for name, rows in probe_rows.items():
        sheets[name] = sample_rows(rows, name)

    # Corpus coverage.
    counts, files = read_corpus(corpus_folders, encoding)
    tokens = sum(counts.values())
    validators = {
        "hunspell_player": v.player,
        "hunspell_strict": strict.__contains__,
        "generated": generated.__contains__,
        "generated_base": generated_base.__contains__,
    }
    report.add(
        "## Corpus coverage",
        "",
        f"{len(files)} files, {tokens:,} playable word tokens, {len(counts):,} word types. "
        "Corpus words are nearly all real, so a lower coverage means more real words "
        "rejected.",
        "",
    )
    report.table(
        ("validator", "types accepted", "tokens accepted"),
        [(name, *map(_pct, coverage(counts, accept))) for name, accept in validators.items()],
    )

    for name, accept in (("generated", generated.__contains__), ("hunspell_player", v.player)):
        rejected = {w for w in counts if not accept(w)}
        sheets[f"corpus_rejected_by_{name}"] = [
            v.row(w, counts[w]) for w in sample(rejected, SAMPLE_SIZE, f"corpus-{name}")
        ]
        frequent = sorted(rejected, key=lambda w: (-counts[w], w))[:30]
        report.add(
            f"Most frequent corpus words that `{name}` rejects: "
            + ", ".join(f"{w} ({counts[w]})" for w in frequent),
            "",
        )
    for row_list in sheets.values():
        for row in row_list:
            row["frequency"] = str(counts.get(row["form"], 0))

    report.add("## Review sheets", "")
    review_rows = []
    for name, rows in sheets.items():
        path = os.path.join(out_dir, f"{name}.csv")
        write_sheet(path, rows)
        share = verdict_share(read_sheet(path))
        review_rows.append(
            (
                f"`{name}.csv`",
                len(rows),
                describe_share(share),
            )
        )
    report.table(("sheet", "rows", "verdicts"), review_rows)
    report.add(
        f"Seed {SEED}. Corpus: "
        + ", ".join(os.path.relpath(f, _REPO_ROOT) for f in files)
        + f". Took {time.monotonic() - t0:.0f} s."
    )

    summary = os.path.join(out_dir, "summary.md")
    with open(summary, "w", encoding="utf-8") as f:
        f.write(report.text())
    return summary


def sample_rows(rows: List[Dict[str, str]], key: str) -> List[Dict[str, str]]:
    """The sheet-sized deterministic sample of already computed rows."""
    by_form = {r["form"]: r for r in rows}
    return [by_form[f] for f in sample(by_form, SAMPLE_SIZE, key)]


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--corpus", action="append", required=True, help="folder of .txt files")
    parser.add_argument("--encoding", default="utf-8")
    parser.add_argument("--out", default=OUT_DIR)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s - %(message)s")
    print(measure(args.corpus, args.encoding, args.out))


if __name__ == "__main__":
    main()
