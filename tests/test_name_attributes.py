"""Tests for telling names from words among the attributes of fs_lex."""

import unittest

from tools.build_wordlist import is_attribute, without_names
from tools.fs_lex import parse_line
from tools.name_attributes import cases_in_sentences, names_among


class TestCases(unittest.TestCase):
    def test_lowercase_and_capital_inside_a_sentence(self):
        text = ["Ta õpib inglise keelt. Kohtumine oli Jalta lossis."]
        self.assertEqual(cases_in_sentences(text, {"inglise", "jalta"}), ({"inglise"}, {"jalta"}))

    def test_first_word_of_a_sentence_says_nothing(self):
        text = ["Inglise keel on lihtne. Jalta on linn.", "Inglise laev."]
        self.assertEqual(cases_in_sentences(text, {"inglise", "jalta"}), (set(), set()))


class TestNames(unittest.TestCase):
    def test_use_decides(self):
        counts = {"jalta": (0, 61), "moskva": (3, 5837), "läti": (2393, 4973), "türgi": (650, 2724)}
        self.assertEqual(names_among(counts, {"jalta", "läti", "türgi"}), ["jalta", "moskva"])

    def test_unused_word_is_a_name_only_when_the_lexicon_says_so(self):
        counts = {"dvinaa": (0, 0), "kroaadi": (0, 0)}
        self.assertEqual(names_among(counts, {"dvinaa"}), ["dvinaa"])


class TestWithoutNames(unittest.TestCase):
    def _entries(self, *lines):
        return [entry for line in lines for entry in parse_line(line)]

    def test_name_attribute_is_left_out(self):
        entries = self._entries(r"lisa:0094|jalta!\G\!", r"vvs:0093|inglise!\G\!")
        self.assertTrue(all(map(is_attribute, entries)))
        self.assertEqual([e.lemma for e in without_names(entries, {"jalta"})], ["inglise"])

    def test_word_with_the_same_letters_stays(self):
        """moka is a name, and also a noun (mokk, a lip) in another form."""
        entries = self._entries(r"vvs:0093|panama!\S\.16!", r"lisa:0094|panama!\G\!")
        kept = without_names(entries, {"panama"})
        self.assertEqual([(e.lemma, e.pos) for e in kept], [("panama", "S")])


if __name__ == "__main__":
    unittest.main()
