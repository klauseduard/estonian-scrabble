"""Tests for the paradigm generation, with a synthesizer that needs no EstNLTK."""

import os
import tempfile
import unittest

from tools.build_wordlist import (
    BuildError,
    check_models,
    clone_paradigm,
    generate_forms,
    listed_entries,
    read_citation_words,
    read_model_words,
)
from tools.fs_lex import parse_line


def _entry(line):
    (entry,) = parse_line(line)
    return entry


class _Synthesizer:
    """Answers from a table {(lemma, code): forms} and records what was asked."""

    def __init__(self, table):
        self.table = table
        self.asked = []

    def __call__(self, lemma, code, pos):
        self.asked.append((lemma, code))
        return self.table.get((lemma, code), [])


BURKS = _entry(r"nosp:1019|b<urks b<urksi burksi!\S\.22^E^+7!")
EILANE = _entry(r"nosp:1019|eilane eilase eilas[T!\A\.10+9!")
RESTO = _entry(r"nosp:1019|resto!\S\.16!")


class TestGuessedParadigms(unittest.TestCase):
    def test_guess_that_agrees_with_the_lexicon_is_accepted(self):
        guess = _Synthesizer(
            {
                ("burks", "sg g"): ["burksi"],
                ("burks", "sg p"): ["burksi"],
                ("burks", "pl n"): ["burksid"],
            }
        )
        forms = generate_forms([BURKS], _Synthesizer({}), guess)
        self.assertEqual(forms["burks"], {"burks", "burksi", "burksid"})

    def test_guess_that_contradicts_the_lexicon_is_rejected(self):
        guess = _Synthesizer(
            {
                ("resto", "sg g"): ["restose"],
                ("resto", "sg p"): ["restost"],
                ("resto", "pl n"): ["restosed"],
            }
        )
        self.assertEqual(generate_forms([RESTO], _Synthesizer({}), guess)["resto"], {"resto"})

    def test_guess_is_rejected_when_the_lexicon_line_cannot_check_it(self):
        guess = _Synthesizer({("eilane", "sg g"): ["eilane"], ("eilane", "pl n"): ["eilaned"]})
        self.assertEqual(generate_forms([EILANE], _Synthesizer({}), guess)["eilane"], {"eilane"})

    def test_word_that_the_lexicon_inflects_is_never_guessed(self):
        known = _Synthesizer({("burks", "sg g"): ["burksi"]})
        guess = _Synthesizer({("burks", "sg g"): ["burksi"], ("burks", "sg p"): ["burksi"]})
        generate_forms([BURKS], known, guess)
        self.assertEqual(guess.asked, [])


class TestCitationWords(unittest.TestCase):
    def test_a_citation_word_is_not_listed(self):
        lines = [
            "nosp:1019|sh<ot sh<otti shoti!\\Sn\\.22^E^!\n",
            "nosp:1020|st<eik st<eiki steigi!\\Sn\\.22^E^!\n",
        ]
        self.assertEqual([e.lemma for e in listed_entries(lines)], ["steik"])

    def test_no_file_adds_what_the_other_one_leaves_out(self):
        self.assertEqual({word for word, _ in read_model_words()} & read_citation_words(), set())


class TestModelWords(unittest.TestCase):
    def test_clone_replaces_what_differs_before_the_shared_ending(self):
        kaup = {"kaup", "kauba", "kaupa", "kaubal", "kaupu"}
        self.assertEqual(
            clone_paradigm("laup", "kaup", kaup), {"laup", "lauba", "laupa", "laubal", "laupu"}
        )

    def test_clone_of_a_compound_from_its_last_part(self):
        self.assertEqual(
            clone_paradigm("maitsekaste", "kaste", {"kaste", "kastme", "kastmed"}),
            {"maitsekaste", "maitsekastme", "maitsekastmed"},
        )

    def test_model_without_a_shared_ending_stops_the_build(self):
        with self.assertRaises(BuildError):
            clone_paradigm("laup", "maja", {"maja"})

    def test_model_form_that_changes_the_differing_part_stops_the_build(self):
        # The shared ending of laud and kõud is "ud"; a form such as "xyz" does
        # not start with the model's own beginning, so nothing can replace it.
        with self.assertRaises(BuildError):
            clone_paradigm("kõud", "laud", {"laud", "xyz"})

    def test_model_must_be_an_inflecting_lemma(self):
        check_models([("kiirburks", "burks")], [BURKS])
        with self.assertRaisesRegex(BuildError, "taksi"):
            check_models([("koolrabi", "taksi")], [BURKS])

    def test_file_format(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "model_words.txt")
            with open(path, "w", encoding="utf-8") as f:
                f.write("# comment\n\nlaup kaup  # forehead\nkookos lootos\n")
            self.assertEqual(read_model_words(path), [("laup", "kaup"), ("kookos", "lootos")])
            with open(path, "w", encoding="utf-8") as f:
                f.write("hinnanguliselt -\n")
            self.assertEqual(read_model_words(path), [("hinnanguliselt", None)])
            with open(path, "w", encoding="utf-8") as f:
                f.write("laup\n")
            with self.assertRaises(BuildError):
                read_model_words(path)


if __name__ == "__main__":
    unittest.main()
