"""The best results of people, for the window «Parimad tulemused» at the end of a game.

Each kind of game and each number of players has a table of its own, because
their scores cannot be compared: with four players each has half as many turns
as with two. A result comes here only when the player asks for it, since the
name is then public.

The file holds every result with its day, also those that better ones pushed out
of the table, so that a later version can show a month or a year. Nothing gives
the day to a page yet.
"""

import datetime
import json
import logging
import os
import secrets
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

PATH_ENV = "SCRABBLE_RESULTS"
SHOWN = 5  # results in a table
MAX_BYTES = 5_000_000  # some 30,000 results

_FIELDS = {"id": str, "day": str, "kind": str, "players": int, "score": int, "name": str}


class Results:
    """The results in a file, or none at all when there is no path."""

    def __init__(self, path: Optional[str], max_bytes: int = MAX_BYTES):
        self._path = path
        self._max_bytes = max_bytes
        self._all: List[Dict[str, Any]] = self._read()  # in the order of time

    @property
    def is_on(self) -> bool:
        return self._path is not None

    def place_of(self, result: Dict[str, Any]) -> Optional[int]:
        """Which place this result would take, or None when the table would not show it."""
        if self._path is None or self._is_full():
            return None
        place = 1 + sum(r["score"] >= result["score"] for r in self._table_of(result))
        return place if place <= SHOWN else None

    def add(self, result: Dict[str, Any], name: str) -> Optional[int]:
        """Put the result into its table and return the place, or None if that was not possible."""
        place = self.place_of(result)
        if place is None:
            return None
        day = datetime.date.today().isoformat()
        entry = {"id": secrets.token_hex(6), "day": day, "name": name, **result}
        try:
            os.makedirs(os.path.dirname(os.path.abspath(self._path)), exist_ok=True)
            begin = "" if self._ends_with_a_line() else "\n"
            with open(self._path, "a", encoding="utf-8") as f:
                f.write(begin + json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError as e:
            logger.warning("Could not write a result to %s: %s", self._path, e)
            return None
        self._all.append(entry)
        return place

    def tables(self) -> Dict[str, Dict[str, List[Dict[str, Any]]]]:
        """{kind: {number of players: the best results}}, without empty tables, for everybody."""
        tables: Dict[str, Dict[str, List[Dict[str, Any]]]] = {}
        for result in sorted(self._all, key=lambda r: -r["score"]):  # stable: the older one first
            table = tables.setdefault(result["kind"], {}).setdefault(str(result["players"]), [])
            if len(table) < SHOWN:
                table.append({key: result[key] for key in ("name", "score", "against")})
        return tables

    def everything(self) -> List[Dict[str, Any]]:
        """All results, the newest first, for whoever runs the server."""
        return [{k: v for k, v in r.items() if k != "day"} for r in reversed(self._all)]

    def remove(self, result_id: str) -> bool:
        """Delete one, such as a result with an ugly name. Return whether it was there."""
        rest = [r for r in self._all if r["id"] != result_id]
        if len(rest) == len(self._all):
            return False
        part = f"{self._path}.part"
        with open(part, "w", encoding="utf-8") as f:
            f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in rest)
        os.replace(part, self._path)
        self._all = rest
        return True

    def _table_of(self, result: Dict[str, Any]) -> List[Dict[str, Any]]:
        same = (result["kind"], result["players"])
        return [r for r in self._all if (r["kind"], r["players"]) == same]

    def _ends_with_a_line(self) -> bool:
        """Whether the last line is whole; a full disk can break it off."""
        if not os.path.exists(self._path) or os.path.getsize(self._path) == 0:
            return True
        with open(self._path, "rb") as f:
            f.seek(-1, os.SEEK_END)
            return f.read() == b"\n"

    def _is_full(self) -> bool:
        return os.path.exists(self._path) and os.path.getsize(self._path) >= self._max_bytes

    def _read(self) -> List[Dict[str, Any]]:
        if self._path is None or not os.path.exists(self._path):
            return []
        found = []
        # As bytes: a line can break off inside a letter such as ü, and a text file
        # would raise the error here at the loop, where no line can be left out
        with open(self._path, "rb") as f:
            for line in f:
                try:
                    entry = json.loads(line)
                    if not all(type(entry[key]) is kind for key, kind in _FIELDS.items()):
                        raise ValueError("a field has another type")
                    entry["against"]["people"], entry["against"]["easy"], entry["against"]["strong"]
                except (ValueError, KeyError, TypeError):
                    # The disk was full in the middle of a line; the others are still right
                    logger.warning("A line of %s is no result and is left out", self._path)
                    continue
                found.append(entry)
        return found
