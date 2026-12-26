"""Rank the words that players wanted and the dictionary lacks.

Reads the file that server/word_log.py writes. Words that all players of a
game approved come first, because real speakers vouched for them. Words that
the generated list holds by now are left out. Copy the good ones into
data/model_words.txt. The page /admin of the server shows the same lists.

A second list holds the words of the computer that players challenged. The
dictionary has them; the bad ones belong into data/blocked_words.txt.

    python -m tools.refused_words FILE [--limit 100]
"""

import argparse

from server.word_log import WordLog, report


def main(argv=None) -> None:
    from wordlist import GeneratedWordList

    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("file")
    parser.add_argument("--limit", type=int, default=100)
    args = parser.parse_args(argv)
    found = report(WordLog(args.file).read(), GeneratedWordList().is_valid_word)
    print(f"{len(found.wanted)} words; the columns are: games that refused it, that approved it")
    for word in found.wanted[: args.limit]:
        print(f"{word.refused:5} {word.approved:5}  {word.word}")
    print(f"{len(found.disputed)} words of the computer that players challenged, with the games")
    for word in found.disputed[: args.limit]:
        print(f"{word.challenged:11}  {word.word}")


if __name__ == "__main__":
    main()
