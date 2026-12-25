"""Rank the words that players wanted and the dictionary lacks.

Reads the file that server/word_log.py writes. Words that all players of a
game approved come first, because real speakers vouched for them. Words that
the generated list holds by now are left out. Copy the good ones into
data/model_words.txt.

    python -m tools.refused_words FILE [--limit 100]
"""

import argparse
import collections
from typing import Callable, Iterable, List, Tuple


def summarise(lines: Iterable[str], known: Callable[[str], bool]) -> List[Tuple[str, int, int]]:
    """(word, games that refused it, games that approved it), the best candidates first."""
    counts = {"refused": collections.Counter(), "approved": collections.Counter()}
    for line in lines:
        _day, outcome, word = line.rstrip("\n").split("\t")
        counts[outcome][word] += 1
    words = [w for w in counts["refused"] | counts["approved"] if not known(w)]
    rows = [(w, counts["refused"][w], counts["approved"][w]) for w in words]
    return sorted(rows, key=lambda row: (-row[2], -row[1], row[0]))


def main(argv=None) -> None:
    from wordlist import GeneratedWordList

    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("file")
    parser.add_argument("--limit", type=int, default=100)
    args = parser.parse_args(argv)
    with open(args.file, encoding="utf-8") as f:
        rows = summarise(f, GeneratedWordList().is_valid_word)
    print(f"{len(rows)} words; the columns are: games that refused it, games that approved it")
    for word, refused, approved in rows[: args.limit]:
        print(f"{refused:5} {approved:5}  {word}")


if __name__ == "__main__":
    main()
