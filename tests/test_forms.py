"""Tests for the index of forms: of which words a form on the board can be, and in which case."""

import os
import re
import tempfile
import unittest
from pathlib import Path

from game.forms import (
    CASES,
    FIELDS,
    NOMINAL_CODES,
    VERB_CODES,
    VERB_FIELDS,
    WORD_CLASSES,
    FormIndex,
    FormIndexUnavailableError,
    Reading,
)
from tools.build_forms import check_known_readings, of_attested, of_entries, of_models
from tools.build_wordlist import BuildError
from tools.fs_lex import Entry, Kind

INDEX = FormIndex.build(
    {
        "väil": {Reading("väil", "sg n"), Reading("väi", "sg ad")},
        "väila": {Reading("väil", "sg g"), Reading("väil", "sg p")},
        "maja": {Reading("maja", "sg p"), Reading("maja", "sg n"), Reading("maja", "sg g")},
        "majaga": {Reading("maja", "sg kom")},
        "majja": {Reading("maja", "adt")},
        "loeb": {Reading("lugema", "b")},
        "toas": {Reading("tuba", "sg in")},
        "palgi": {Reading("palk", "sg g"), Reading("palgima", "o")},
        "väljas": {Reading("väljas", "D"), Reading("väli", "sg in")},
    }
)


class TestFormIndex(unittest.TestCase):
    def test_a_form_of_two_words_has_both_and_the_word_itself_comes_first(self):
        self.assertEqual(
            INDEX.readings_of("VÄIL"), [Reading("väil", "sg n"), Reading("väi", "sg ad")]
        )

    def test_the_forms_of_one_word_come_in_the_traditional_order(self):
        codes = [reading.code for reading in INDEX.readings_of("maja")]
        self.assertEqual(codes, ["sg n", "sg g", "sg p"])

    def test_the_stem_may_change(self):
        self.assertEqual(INDEX.readings_of("toas"), [Reading("tuba", "sg in")])
        self.assertEqual(INDEX.readings_of("loeb"), [Reading("lugema", "b")])

    def test_a_word_that_goes_on_in_a_longer_one_is_kept_apart(self):
        self.assertEqual(
            INDEX.readings_of("väila"), [Reading("väil", "sg g"), Reading("väil", "sg p")]
        )

    def test_words_that_the_index_lacks_have_no_reading(self):
        for word in ("ja", "majag", "majagagi", "", "väilaga"):
            self.assertEqual(INDEX.readings_of(word), [], word)
            self.assertEqual(INDEX.fields_of(word), (), word)

    def test_a_noun_has_the_fields_of_its_cases(self):
        self.assertEqual(INDEX.fields_of("maja"), ("n", "g", "p"))
        self.assertEqual(INDEX.fields_of("VÄIL"), ("n", "ad"))
        self.assertEqual(INDEX.fields_of("majja"), ("ill",))
        self.assertEqual(INDEX.fields_of("loeb"), ("3sg",))

    def test_the_forms_of_a_verb_have_their_fields_and_some_have_two(self):
        index = FormIndex.build(
            {form: {Reading("lugema", code)} for form, (code, _) in self.OF_LUGEMA.items()}
        )
        for form, (_, fields) in self.OF_LUGEMA.items():
            self.assertEqual(index.fields_of(form), fields, form)

    # loeta is left out on purpose: of many verbs that form looks like lugeda (joosta, laulda)
    OF_LUGEMA = {
        "loen": ("n", ("1sg",)),
        "loed": ("d", ("2sg",)),
        "loeb": ("b", ("3sg",)),
        "loeme": ("me", ("1pl",)),
        "loete": ("te", ("2pl",)),
        "loevad": ("vad", ("3pl",)),
        "lugesin": ("sin", ("past",)),
        "luges": ("s", ("past",)),
        "loetakse": ("takse", ("impersonal",)),
        "loeti": ("ti", ("past", "impersonal")),
        "loe": ("o", ("imperative",)),
        "lugegu": ("gu", ("imperative",)),
        "loetagu": ("tagu", ("impersonal", "imperative")),
        "loeks": ("ks", ("conditional",)),
        "lugenuks": ("nuks", ("conditional",)),
        "loetaks": ("taks", ("impersonal", "conditional")),
        "lugema": ("ma", ("supine",)),
        "lugemata": ("mata", ("supine",)),
        "lugeda": ("da", ("da",)),
        "lugedes": ("des", ("des",)),
        "lugev": ("v", ("participle",)),
        "loetud": ("tud", ("participle",)),
        "loeta": ("ta", ()),
        "lugevat": ("vat", ()),
    }

    def test_a_form_of_a_noun_and_of_a_verb_has_the_fields_of_both(self):
        index = FormIndex.build({"tuli": {Reading("tuli", "sg n"), Reading("tulema", "s")}})
        self.assertEqual(index.fields_of("tuli"), ("n", "past"))
        self.assertEqual(index.lemmas_in_field("tuli", "past"), ["tulema"])
        self.assertEqual(index.lemmas_in_field("tuli", "n"), ["tuli"])

    def test_the_lemma_of_a_case_is_told_only_when_there_is_a_choice(self):
        self.assertEqual(INDEX.lemmas_in_field("väil", "ad"), ["väi"])
        self.assertEqual(INDEX.lemmas_in_field("väil", "n"), ["väil"])
        self.assertEqual(INDEX.lemmas_in_field("palgi", "g"), ["palk"])
        self.assertEqual(INDEX.lemmas_in_field("maja", "g"), [])

    def test_every_code_survives_the_file(self):
        codes = (*NOMINAL_CODES, *VERB_CODES, "D", "I", "A", "G", "K", "J")
        readings = {"kass": {Reading("kassima", code) for code in codes}}
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "forms.marshal")
            FormIndex.build(readings).save(path)
            self.assertEqual(set(FormIndex.load(path).readings_of("kass")), readings["kass"])

    def test_a_missing_file_is_an_error_and_not_an_index_without_forms(self):
        with self.assertRaises(FormIndexUnavailableError):
            FormIndex.load("/nowhere/forms.marshal")

    def test_each_of_the_two_cards_has_fourteen_fields(self):
        self.assertEqual((len(CASES), len(VERB_FIELDS), len(FIELDS)), (14, 14, 28))


MAJA = {"sg n": ["maja"], "sg g": ["maja"], "sg kom": ["majaga"], "adt": ["majja"]}


def _synthesize(paradigms):
    """As Vabamorf does it: verb codes with the part of speech V, and nominal ones without."""

    def synthesize(lemma, code, pos):
        assert (pos == "V") == (code in VERB_CODES), (code, pos)
        return paradigms.get(lemma, {}).get(code, [])

    return synthesize


NOTHING = _synthesize({})


class TestBuildForms(unittest.TestCase):
    def test_the_code_of_the_synthesis_is_the_form(self):
        entries = [Entry("maja", "S", Kind.NOMINAL, False)]
        readings = of_entries(entries, _synthesize({"maja": MAJA}), NOTHING)
        self.assertEqual(readings["maja"], {Reading("maja", "sg n"), Reading("maja", "sg g")})
        self.assertEqual(readings["majja"], {Reading("maja", "adt")})

    def test_a_form_of_two_words_gets_both(self):
        entries = [Entry(lemma, "S", Kind.NOMINAL, False) for lemma in ("väil", "väi")]
        paradigms = {"väil": {"sg n": ["väil"]}, "väi": {"sg ad": ["väil"]}}
        readings = of_entries(entries, _synthesize(paradigms), NOTHING)
        self.assertEqual(readings["väil"], {Reading("väil", "sg n"), Reading("väi", "sg ad")})

    def test_verbs_have_their_own_codes(self):
        entries = [Entry("lugema", "V", Kind.VERB, False)]
        readings = of_entries(entries, _synthesize({"lugema": {"b": ["loeb"]}}), NOTHING)
        self.assertEqual(readings, {"loeb": {Reading("lugema", "b")}})

    def test_a_word_that_does_not_inflect_is_told_by_its_class(self):
        entries = [
            Entry("väljas", "D", Kind.FIXED, False),
            Entry("sorakil", "DA", Kind.FIXED, False),
            Entry("kuulukse", "V", Kind.FIXED, False),
            Entry("iseendaga", "P", Kind.FIXED, False),
        ]
        readings = of_entries(entries, NOTHING, NOTHING)
        self.assertEqual(readings["väljas"], {Reading("väljas", "D")})
        self.assertEqual(readings["sorakil"], {Reading("sorakil", "D"), Reading("sorakil", "A")})
        # Forms from a table, whose lemma the lexicon line does not say
        self.assertNotIn("kuulukse", readings)
        self.assertNotIn("iseendaga", readings)

    def test_a_guess_counts_only_when_the_lexicon_line_confirms_it(self):
        def burks(genitive):
            return Entry("burks", "S", Kind.NOMINAL, False, ("burks", genitive, genitive), 22)

        paradigm = {"sg g": ["burksi"], "sg p": ["burksi"], "sg kom": ["burksiga"]}
        guess = _synthesize({"burks": paradigm})
        nothing = _synthesize({"burks": {"sg n": ["burks"]}})
        self.assertNotIn("burksiga", of_entries([burks("burksa")], nothing, guess))
        readings = of_entries([burks("burksi")], nothing, guess)
        self.assertEqual(readings["burksiga"], {Reading("burks", "sg kom")})

    def test_a_model_word_lends_its_forms(self):
        paradigms = {
            "kaup": {"sg n": ["kaup"], "sg all": ["kaubale"]},
            "kaupama": {"b": ["kaupab"]},
        }
        models = [("laup", "kaup"), ("raupama", "kaupama"), ("aega", None)]
        readings = of_models(models, {"kaupama"}, _synthesize(paradigms))
        self.assertEqual(
            readings,
            {
                "laup": {Reading("laup", "sg n")},
                "laubale": {Reading("laup", "sg all")},
                "raupab": {Reading("raupama", "b")},
            },
        )

    def test_the_analyser_reads_what_the_lemma_does_not_explain(self):
        class Lemma:
            lemma, pos, forms = "esikaas", "S", {"esikaas", "esikaanel"}

        def analyse(words):
            self.assertEqual(words, ["esikaanel"])
            good = {"lemma": "esikaas", "partofspeech": "S", "form": "sg ad"}
            other = {"lemma": "esik", "partofspeech": "H", "form": "sg ad"}
            return [{"analysis": [good, other]}]

        paradigm = {"esikaas": {"sg n": ["esikaas"], "sg ad": ["esikaasal"]}}
        readings, analysed = of_attested([Lemma], _synthesize(paradigm), analyse)
        self.assertEqual(
            readings,
            {"esikaas": {Reading("esikaas", "sg n")}, "esikaanel": {Reading("esikaas", "sg ad")}},
        )
        self.assertEqual(analysed, 1)

    def test_a_word_that_does_not_change_does_not_stand_in_every_case(self):
        """The synthesizer returns such a word under each code, as if it had all the cases."""
        always = dict.fromkeys(NOMINAL_CODES, ["ülihästi"])
        laup = dict.fromkeys(NOMINAL_CODES, ["laup"])

        class Lemma:
            lemma, pos, forms = "ülihästi", "D", {"ülihästi"}

        def analyse(words):
            self.assertEqual(words, ["ülihästi"])
            return [{"analysis": [{"lemma": "ülihästi", "partofspeech": "D", "form": ""}]}]

        synthesize = _synthesize({"ülihästi": always, "laup": laup})
        readings, _analysed = of_attested([Lemma], synthesize, analyse)
        self.assertEqual(readings, {"ülihästi": {Reading("ülihästi", "D")}})
        entries = [Entry("laup", "S", Kind.NOMINAL, False)]
        self.assertEqual(of_entries(entries, synthesize, NOTHING), {})

    def test_the_build_stops_when_a_known_form_has_other_readings(self):
        known = {"majaga": {("maja", "sg kom")}}
        with self.assertRaises(BuildError):
            check_known_readings(
                {"majaga": {Reading("maja", "sg kom"), Reading("maja", "sg n")}}, known
            )
        check_known_readings({"majaga": {Reading("maja", "sg kom")}}, known)


class TestNamesOnThePage(unittest.TestCase):
    def test_the_page_has_a_name_for_every_form_of_the_game(self):
        web = Path(__file__).parent.parent / "web" / "js" / "forms.js"
        table = web.read_text(encoding="utf-8").split("FORM_NAMES = {")[1].split("};")[0]
        named = {
            quoted or bare: name
            for quoted, bare, name in re.findall(r'(?:"([^"]+)"|\b(\w+)): "([^"]+)"', table)
        }
        # The names of the cases stand on the card (constants.js)
        needed = {"adt", *VERB_CODES, *WORD_CLASSES}
        self.assertEqual(needed - set(named), set())
        self.assertEqual(set(named) - needed, set())


if __name__ == "__main__":
    unittest.main()
