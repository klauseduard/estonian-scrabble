"""Tests for the corpus-attested compounds: markup, word extraction, lemma choice."""

import json
import os
import tempfile
import unittest
from unittest import mock

from tools.attested_compounds import (
    Lemma,
    admitted,
    choose_lemma,
    document_words,
    export,
    forms_with_clitics,
    strip_markup,
)


def _analysis(lemma, root, pos="S"):
    return {"lemma": lemma, "root": root, "partofspeech": pos}


class TestStripMarkup(unittest.TestCase):
    def test_links_keep_their_label(self):
        text = "Tartu [[ülikool|ülikoolis]] ja [[raudtee]] ääres."
        self.assertEqual(strip_markup(text), ["Tartu ülikoolis ja raudtee ääres."])

    def test_nested_templates_refs_and_comments_go(self):
        text = "Maja{{Viide|{{kuupäev|2020}}}}<ref>allikas</ref><!-- märkus --> seisab."
        self.assertEqual(strip_markup(text), ["Maja seisab."])

    def test_file_links_with_nested_links_go(self):
        text = "[[Pilt:Maja.jpg|pisi|Vaade [[Tartu]]st]]Tekst jääb."
        self.assertEqual(strip_markup(text), ["Tekst jääb."])

    def test_table_rows_and_list_markers(self):
        text = "{| class=wikitable\n| lahter\n|}\n* loetelu punkt\n== Pealkiri =="
        self.assertEqual(strip_markup(text), ["loetelu punkt", "Pealkiri"])


class TestDocumentWords(unittest.TestCase):
    def test_capital_inside_a_sentence_is_skipped(self):
        lowercase, initial = document_words(["Jüri läks Tallinnas poodi."])
        self.assertEqual(lowercase, {"läks", "poodi"})
        self.assertEqual(initial, {"jüri"})

    def test_capital_after_a_hyphen_is_a_name(self):
        lowercase, initial = document_words(["riik Lõuna-Ameerika lõunaosas"])
        self.assertNotIn("ameerika", lowercase | initial)

    def test_unplayable_tokens_are_dropped(self):
        lowercase, _ = document_words(["aastal 1999 tk x maja"])
        self.assertEqual(lowercase, {"aastal", "maja"})


class TestChooseLemma(unittest.TestCase):
    def test_compound(self):
        analyses = [_analysis("autokaupmees", "auto_kaup_mees")]
        self.assertEqual(choose_lemma(analyses), ("autokaupmees", "S", "compound"))

    def test_derivation(self):
        analyses = [_analysis("patuke", "patu=ke")]
        self.assertEqual(choose_lemma(analyses), ("patuke", "S", "derivation"))

    def test_disagreeing_lemmas_are_dropped(self):
        analyses = [
            _analysis("valimisaasta", "valimis_aasta"),
            _analysis("valimisaast", "valimi_saast"),
        ]
        self.assertIsNone(choose_lemma(analyses))

    def test_one_lemma_in_several_forms_is_kept(self):
        analyses = [_analysis("sadamapiirkond", "sadama_piirkond")] * 2
        self.assertEqual(choose_lemma(analyses)[0], "sadamapiirkond")

    def test_proper_nouns_and_abbreviations_are_dropped(self):
        self.assertIsNone(choose_lemma([_analysis("lõunaeesti", "lõuna_eesti", "H")]))
        self.assertIsNone(choose_lemma([_analysis("eksmeister", "eks_meister", "Y")]))

    def test_plain_word_is_not_a_candidate(self):
        self.assertIsNone(choose_lemma([_analysis("maja", "maja")]))


class TestAdmitted(unittest.TestCase):
    def test_threshold_uses_the_best_attested_form(self):
        lemmas = [
            Lemma("autokaupmees", "compound", "S", {"autokaupmehed": 1, "autokaupmees": 3}, set()),
            Lemma("eendteder", "compound", "S", {"eendteder": 1}, set()),
            Lemma("patuke", "derivation", "S", {"patukesed": 5}, set()),
        ]
        self.assertEqual([e.lemma for e in admitted(lemmas, 3, {"compound"})], ["autokaupmees"])
        self.assertEqual(len(admitted(lemmas, 1, {"compound", "derivation"})), 3)

    def test_clitic_forms_must_fit_on_the_board(self):
        lemma = Lemma("x", "compound", "S", {"x": 3}, {"maja", "raudteejaamades"})
        forms = forms_with_clitics([lemma])
        self.assertIn("majagi", forms)
        self.assertIn("raudteejaamades", forms)
        self.assertNotIn("raudteejaamadeski", forms)  # 17 letters


class TestExport(unittest.TestCase):
    def test_writes_attested_compounds_only_with_provenance(self):
        lemmas = [
            Lemma("autokaupmees", "compound", "S", {"autokaupmees": 3}, {"autokaupmees"}),
            Lemma("eendteder", "compound", "S", {"eendteder": 2}, {"eendteder"}),
            Lemma("patuke", "derivation", "S", {"patukesed": 9}, {"patukesed"}),
        ]
        meta = {"source": "etwiki-test\t3 articles"}
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "attested_forms.txt")
            with mock.patch("tools.attested_compounds.read_lemmas", return_value=(lemmas, meta)):
                export(out)
            with open(out, encoding="utf-8") as f:
                self.assertEqual(f.read().split(), ["autokaupmees"])
            with open(os.path.join(tmp, "attested_forms.json"), encoding="utf-8") as f:
                written = json.load(f)
        self.assertEqual(written["source"], "etwiki-test\t3 articles")
        self.assertEqual(written["threshold_articles"], 3)
        self.assertEqual(written["kinds"], ["compound"])
        self.assertEqual((written["lemmas"], written["forms"]), (1, 1))


if __name__ == "__main__":
    unittest.main()
