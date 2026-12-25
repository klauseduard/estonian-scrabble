"""Tell the names among Vabamorf's attribute words from ordinary words.

fs_lex lists some 570 words with the tag G: attributes in the genitive that do
not inflect. Some are words (inglise, vene), others are names that the lexicon
also holds in lowercase (jalta, from "Jalta konverents"). Use decides: a word
stays when Estonian Wikipedia writes it in lowercase in at least a tenth of
the articles that use it inside a sentence. That keeps läti (34%) and türgi
(19%), and drops moskva and jalta (0%).

Writes data/name_attributes.txt, which tools/build_wordlist.py leaves out:

    uv run --python 3.12 --isolated python -m tools.name_attributes DUMP

It takes two minutes on 12 cores and is needed again only for a new fs_lex.
"""

import argparse
import collections
import functools
import multiprocessing
import os
from typing import Dict, Iterable, List, Set, Tuple

from tools.attested_compounds import _SENTENCE_OPENERS, _TOKEN_RE, _article_texts, strip_markup
from tools.build_wordlist import FS_LEX_FILE, NAME_ATTRIBUTES_FILE, is_attribute, parse_fs_lex
from tools.fs_lex import proper_noun

# The least share of articles with the word in lowercase
MIN_LOWERCASE_SHARE = 0.1


def cases_in_sentences(paragraphs: Iterable[str], words: Set[str]) -> Tuple[Set[str], Set[str]]:
    """Which of the words a text writes in lowercase, and which with a capital.

    The first word of a sentence says nothing, so it is skipped.
    """
    lowercase: Set[str] = set()
    capitalised: Set[str] = set()
    for paragraph in paragraphs:
        previous = None
        for token in _TOKEN_RE.findall(paragraph):
            starts_sentence = previous is None or previous in _SENTENCE_OPENERS
            previous = token
            word = token.lower()
            if word in words and not starts_sentence:
                (capitalised if token[0].isupper() else lowercase).add(word)
    return lowercase, capitalised


def names_among(counts: Dict[str, Tuple[int, int]], listed_names: Set[str]) -> List[str]:
    """The words that are names, given {word: (articles lowercase, articles capitalised)}.

    A word that the texts never use is a name when fs_lex lists it as one too.
    """
    names = []
    for word, (lowercase, capitalised) in counts.items():
        used = lowercase + capitalised
        if lowercase / used < MIN_LOWERCASE_SHARE if used else word in listed_names:
            names.append(word)
    return sorted(names)


def _cases_of(wikitext: str, words: Set[str]) -> Tuple[Set[str], Set[str]]:
    return cases_in_sentences(strip_markup(wikitext), words)


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("dump", help="etwiki-*-pages-articles.xml.bz2")
    args = parser.parse_args(argv)
    with open(FS_LEX_FILE, encoding="utf-8") as f:
        lines = f.readlines()
    words = {e.lemma for e in parse_fs_lex(lines) if is_attribute(e)}
    lowercase: collections.Counter = collections.Counter()
    capitalised: collections.Counter = collections.Counter()
    with multiprocessing.Pool(max(1, (os.cpu_count() or 2) * 3 // 4)) as pool:
        work = functools.partial(_cases_of, words=words)
        for low, high in pool.imap_unordered(work, _article_texts(args.dump), chunksize=128):
            lowercase.update(low)
            capitalised.update(high)
    counts = {word: (lowercase[word], capitalised[word]) for word in words}
    names = names_among(counts, {n for n in map(proper_noun, lines) if n})
    with open(NAME_ATTRIBUTES_FILE, "w", encoding="utf-8") as f:
        f.write("# Names that fs_lex also lists in lowercase (tag G), such as jalta.\n")
        f.write(f"# Written by tools/name_attributes.py from {os.path.basename(args.dump)}.\n")
        f.writelines(name + "\n" for name in names)
    print(f"{len(names)} of {len(words)} words are names: {NAME_ATTRIBUTES_FILE}")


if __name__ == "__main__":
    main()
