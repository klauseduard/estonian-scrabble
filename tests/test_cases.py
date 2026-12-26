"""Tests for the index of cases: which case a form on the board can stand in."""

import os
import tempfile
import unittest

from game.cases import CASES, CaseIndex, CaseIndexUnavailableError
from tools.build_cases import cases_of_entries, cases_of_models, check_known_cases
from tools.build_wordlist import BuildError
from tools.fs_lex import Entry, Kind

MAJA = {
    "sg n": ["maja"],
    "sg g": ["maja"],
    "sg p": ["maja"],
    "sg kom": ["majaga"],
    "pl kom": ["majadega"],
    "adt": ["majja"],
}


def _synthesize(paradigms):
    return lambda lemma, code, pos: paradigms.get(lemma, {}).get(code, [])


class TestCaseIndex(unittest.TestCase):
    def test_a_form_keeps_all_its_cases_in_the_traditional_order(self):
        index = CaseIndex.build({"maja": {"p", "n", "g"}, "majaga": {"kom"}})
        self.assertEqual(index.cases_of("maja"), ("n", "g", "p"))
        self.assertEqual(index.cases_of("MAJAGA"), ("kom",))

    def test_a_word_without_a_case_has_none(self):
        index = CaseIndex.build({"majaga": {"kom"}})
        for word in ("ja", "majag", "majagagi", ""):
            self.assertEqual(index.cases_of(word), (), word)

    def test_the_index_survives_the_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "cases.marshal")
            CaseIndex.build({"majas": {"in"}}).save(path)
            self.assertEqual(CaseIndex.load(path).cases_of("majas"), ("in",))

    def test_a_missing_file_is_an_error_and_not_an_index_without_cases(self):
        with self.assertRaises(CaseIndexUnavailableError):
            CaseIndex.load("/nowhere/cases.marshal")

    def test_there_are_fourteen_cases(self):
        self.assertEqual(len(CASES), 14)


class TestBuildCases(unittest.TestCase):
    def test_the_code_of_the_synthesis_is_the_case(self):
        entries = [Entry("maja", "S", Kind.NOMINAL, False)]
        cases = cases_of_entries(entries, _synthesize({"maja": MAJA}), _synthesize({}))
        self.assertEqual(cases["maja"], {"n", "g", "p"})
        self.assertEqual(cases["majaga"], {"kom"})
        self.assertEqual(cases["majadega"], {"kom"})

    def test_the_short_illative_is_an_illative(self):
        entries = [Entry("maja", "S", Kind.NOMINAL, False)]
        cases = cases_of_entries(entries, _synthesize({"maja": MAJA}), _synthesize({}))
        self.assertEqual(cases["majja"], {"ill"})

    def test_words_of_two_lemmas_get_the_cases_of_both(self):
        entries = [Entry(lemma, "S", Kind.NOMINAL, False) for lemma in ("palk", "palgi")]
        paradigms = {"palk": {"sg g": ["palgi"]}, "palgi": {"sg n": ["palgi"]}}
        cases = cases_of_entries(entries, _synthesize(paradigms), _synthesize({}))
        self.assertEqual(cases["palgi"], {"n", "g"})

    def test_verbs_and_uninflected_words_have_no_case(self):
        entries = [Entry("lugema", "V", Kind.VERB, False), Entry("ja", "J", Kind.FIXED, False)]
        paradigms = {"lugema": {"sg n": ["loeb"]}, "ja": {"sg n": ["ja"]}}
        self.assertEqual(cases_of_entries(entries, _synthesize(paradigms), _synthesize({})), {})

    def test_a_guess_counts_only_when_the_lexicon_line_confirms_it(self):
        burks = Entry("burks", "S", Kind.NOMINAL, False, ("burks", "b<urksi", "burksi"), 22)
        good = Entry("burks", "S", Kind.NOMINAL, False, ("burks", "burksi", "burksi"), 22)
        guess = _synthesize(
            {"burks": {"sg g": ["burksi"], "sg p": ["burksi"], "sg kom": ["burksiga"]}}
        )
        nothing = _synthesize({"burks": {"sg n": ["burks"]}})
        self.assertNotIn("burksiga", cases_of_entries([burks], nothing, guess))
        self.assertEqual(cases_of_entries([good], nothing, guess)["burksiga"], {"kom"})

    def test_a_model_word_lends_its_cases(self):
        kaup = {"sg n": ["kaup"], "sg g": ["kauba"], "sg all": ["kaubale"]}
        cases = cases_of_models([("laup", "kaup"), ("aega", None)], _synthesize({"kaup": kaup}))
        self.assertEqual(cases, {"laup": {"n"}, "lauba": {"g"}, "laubale": {"all"}})

    def test_the_build_stops_when_a_known_form_has_other_cases(self):
        with self.assertRaises(BuildError):
            check_known_cases({"majaga": {"kom", "n"}}, {"majaga": ("kom",)})
        check_known_cases({"majaga": {"kom"}}, {"majaga": ("kom",)})


if __name__ == "__main__":
    unittest.main()
