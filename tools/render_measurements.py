"""Render measurements/summary.md and the review sheets into one HTML page.

The page is published as a claude.ai artifact, where reviewers enter
verdicts. Verdicts are stored in the artifact's database, and Claude copies
them back into measurements/*.csv, which stay the source of truth: the
page shows a sheet's CSV verdict until someone changes it on the page.

Usage: python -m tools.render_measurements OUTPUT.html
"""

import csv
import json
import os
import sys
from typing import Dict, List

_TOOLS = os.path.dirname(os.path.abspath(__file__))
_REPO_ROOT = os.path.dirname(_TOOLS)
MEASUREMENTS_DIR = os.path.join(_REPO_ROOT, "measurements")
TEMPLATE = os.path.join(_TOOLS, "measurements_page.html")
SHEETS = (
    "generated_only",
    "strict_only",
    "clitic_forms",
    "compound_random",
    "compound_real",
    "corpus_rejected_by_generated",
    "corpus_rejected_by_hunspell_player",
    "attested_compounds",
)


def _table_after(summary: str, heading: str) -> Dict[str, List]:
    lines = []
    for line in summary.split(heading, 1)[1].strip().splitlines():
        if line.startswith("|"):
            lines.append(line)
        elif lines:
            break
    rows = [[c.strip() for c in line.strip("|").split("|")] for line in lines]
    return {"head": rows[0], "rows": rows[2:]}


def _line_starting(summary: str, start: str) -> str:
    return next((line for line in summary.splitlines() if line.startswith(start)), "")


def page_data(measurements_dir: str = MEASUREMENTS_DIR) -> dict:
    with open(os.path.join(measurements_dir, "summary.md"), encoding="utf-8") as f:
        summary = f.read()
    sheets = {}
    for name in SHEETS:
        with open(os.path.join(measurements_dir, name + ".csv"), encoding="utf-8", newline="") as f:
            sheets[name] = [
                [
                    r["form"],
                    int(r["frequency"] or 0),
                    r["hunspell_player"] == "yes",
                    r["hunspell_strict"] == "yes",
                    r["generated"] == "yes",
                    r["verdict"],
                    r["note"],
                ]
                for r in csv.DictReader(f)
            ]
    return {
        "sets": _table_after(summary, "## Set comparison with the strict Hunspell forms"),
        "probe": _table_after(summary, "## Compound probe"),
        "corpus": _table_after(summary, "## Corpus coverage"),
        "corpusNote": _line_starting(summary, "2 files") or _line_starting(summary, "1 files"),
        "playerCheck": _line_starting(summary, "Of "),
        "strictTotal": _line_starting(summary, "The strict Hunspell list"),
        "frequent": {
            "generated": _line_starting(summary, "Most frequent corpus words that `generated`"),
            "hunspell_player": _line_starting(
                summary, "Most frequent corpus words that `hunspell_player`"
            ),
        },
        "footer": _line_starting(summary, "Seed "),
        "sheets": sheets,
    }


def render(out_path: str) -> str:
    with open(TEMPLATE, encoding="utf-8") as f:
        template = f.read()
    # JSON inside <script>: escape "<" so no value can close the element.
    payload = json.dumps(page_data(), ensure_ascii=False).replace("<", "\\u003c")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(template.replace("/*DATA*/null", payload))
    return out_path


if __name__ == "__main__":
    print(render(sys.argv[1]))
