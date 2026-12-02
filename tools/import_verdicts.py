"""Copy verdicts entered on the measurements page into measurements/*.csv.

The page saves one database document per reviewed form, with the fields
sheet, form, verdict and note. Claude exports the collection with the
ArtifactData tool (``list`` with ``out_dir``), which writes one JSON file per
document; this tool reads those files and updates the matching CSV rows. A
document for a form that is no longer in its sheet is reported, not dropped
silently.

Usage: python -m tools.import_verdicts EXPORT_DIR
"""

import csv
import json
import os
import sys
from typing import Dict, List, Tuple

from tools.measure_lexicons import COLUMNS, OUT_DIR, VERDICTS, read_sheet


def read_export(export_dir: str) -> Dict[Tuple[str, str], Dict[str, str]]:
    """Verdicts by (sheet, form) from a directory tree of exported JSON documents."""
    verdicts = {}
    for root, _dirs, names in os.walk(export_dir):
        for name in sorted(names):
            if not name.endswith(".json"):
                continue
            with open(os.path.join(root, name), encoding="utf-8") as f:
                doc = json.load(f)
            body = doc.get("data", doc)
            verdict = str(body.get("verdict", ""))
            if verdict and verdict not in VERDICTS:
                raise ValueError(f"{name}: unknown verdict {verdict!r}")
            verdicts[(str(body["sheet"]), str(body["form"]))] = {
                "verdict": verdict,
                "note": str(body.get("note", "")),
            }
    return verdicts


def apply_verdicts(
    verdicts: Dict[Tuple[str, str], Dict[str, str]], out_dir: str = OUT_DIR
) -> Tuple[int, List[Tuple[str, str]]]:
    """Write the verdicts into the sheets. Returns the rows updated and the unmatched keys."""
    by_sheet: Dict[str, Dict[str, Dict[str, str]]] = {}
    for (sheet, form), value in verdicts.items():
        by_sheet.setdefault(sheet, {})[form] = value
    updated = 0
    unmatched = []
    for sheet, forms in by_sheet.items():
        path = os.path.join(out_dir, sheet + ".csv")
        rows = read_sheet(path)
        known = {r["form"] for r in rows}
        unmatched += [(sheet, f) for f in forms if f not in known]
        for row in rows:
            value = forms.get(row["form"])
            if value is not None and (row["verdict"], row["note"]) != (
                value["verdict"],
                value["note"],
            ):
                row.update(value)
                updated += 1
        if rows:
            with open(path, "w", encoding="utf-8", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=COLUMNS)
                writer.writeheader()
                writer.writerows(rows)
    return updated, sorted(unmatched)


if __name__ == "__main__":
    count, missing = apply_verdicts(read_export(sys.argv[1]))
    print(f"{count} rows updated")
    for sheet, form in missing:
        print(f"not in {sheet}.csv: {form}")
