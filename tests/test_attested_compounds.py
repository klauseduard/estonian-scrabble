"""Tests for the corpus-attested compounds: markup, word extraction, lemma choice."""

import json
import os
import tempfile
import unittest
from unittest import mock

from tools.attested_compounds import (
    Lemma,
    adjectives_of,
    admitted,
    choose_lemma,
    document_words,
    export,
    exported,
    forms_with_clitics,
    has_citation_word,
    merge_paradigms,
    paradigm_from_head,
    read_names,
    review_sample,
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

    def test_the_part_before_a_hyphen_counts_only_with_other_evidence(self):
        """koldnokk-soopart is a duck with a yellow beak, but no koldnokk exists."""
        sure, unsure = document_words(["see on koldnokk-soopart ja kaldajooksik, kõnelemis-"])
        self.assertEqual(unsure, {"koldnokk", "kõnelemis"})
        self.assertEqual(sure, {"see", "on", "soopart", "ja", "kaldajooksik"})

    def test_a_dash_between_words_is_no_hyphen(self):
        lowercase, _ = document_words(["see on maja - suur maja", "teisipäev–neljapäev"])
        self.assertIn("maja", lowercase)
        self.assertIn("teisipäev", lowercase)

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


class TestParadigmFromHead(unittest.TestCase):
    """Vabamorf inflects some compounds wrongly although it inflects their last part."""

    TIPP = {"sg g": ["tipi", "tipu"], "sg p": ["tippi", "tippu"], "sg in": ["tipis", "tipus"]}
    KAAS = {"sg g": ["kaane"], "sg p": ["kaant"], "pl n": ["kaaned"]}

    @staticmethod
    def _synth(table):
        return lambda lemma, code: table.get(code, [])

    def test_attested_forms_choose_between_homonyms(self):
        forms = paradigm_from_head(
            "lõuna_tipp", {"lõunatipu", "lõunatippu", "lõunatipus"}, self._synth(self.TIPP)
        )
        self.assertEqual(forms, {"lõunatipp", "lõunatipu", "lõunatippu", "lõunatipus"})

    def test_one_attested_form_is_enough_to_choose_a_homonym(self):
        forms = paradigm_from_head("oksa_tipp", {"oksatipus"}, self._synth(self.TIPP))
        self.assertEqual(forms, {"oksatipp", "oksatipu", "oksatippu", "oksatipus"})

    def test_single_paradigm(self):
        forms = paradigm_from_head("esi_kaas", {"esikaaned"}, self._synth(self.KAAS))
        self.assertEqual(forms, {"esikaas", "esikaane", "esikaant", "esikaaned"})

    def test_no_paradigm_when_the_head_does_not_explain_the_attested_forms(self):
        forms = paradigm_from_head("erand_juht", {"erandjuhtumit"}, self._synth(self.KAAS))
        self.assertIsNone(forms)


class TestMergeParadigms(unittest.TestCase):
    def test_paradigm_that_the_corpus_never_uses_is_replaced(self):
        merged = merge_paradigms(
            "esikaas", {"esikaas", "esikaasa"}, {"esikaas", "esikaane"}, {"esikaas", "esikaane"}
        )
        self.assertEqual(merged, {"esikaas", "esikaane"})

    def test_paradigm_that_the_corpus_uses_keeps_its_parallel_forms(self):
        merged = merge_paradigms(
            "linnapealik",
            {"linnapealik", "linnapealikud", "linnapealike"},
            {"linnapealik", "linnapealikud", "linnapealikuid"},
            {"linnapealikud", "linnapealikuid"},
        )
        self.assertIn("linnapealike", merged)
        self.assertIn("linnapealikuid", merged)


class TestExported(unittest.TestCase):
    """Which lemmas the served list admits."""

    MINE = {"tantsima", "sõitma"}

    def _names(self, *lemmas):
        return [e.lemma for e in exported(lemmas, self.MINE)]

    def test_compound_at_the_threshold(self):
        self.assertEqual(
            self._names(
                Lemma("autokaupmees", "compound", "S", {"autokaupmees": 3}, set()),
                Lemma("eendteder", "compound", "S", {"eendteder": 2}, set()),
            ),
            ["autokaupmees"],
        )

    def test_name_stays_out(self):
        """The corpus counts say nothing about case, so Emajõgi looks like a word."""
        lemmas = [
            Lemma("emajõgi", "compound", "S", {"emajõe": 201}, set()),
            Lemma("jõesuu", "compound", "S", {"jõesuu": 50}, set()),
        ]
        chosen = exported(lemmas, self.MINE, names={"emajõgi"})
        self.assertEqual([e.lemma for e in chosen], ["jõesuu"])

    def test_action_noun_in_mine_needs_one_article(self):
        self.assertEqual(
            self._names(Lemma("tantsimine", "derivation", "S", {"tantsimise": 1}, set())),
            ["tantsimine"],
        )

    def test_reviewed_derivation(self):
        """The dictionary has it, so one article is enough; the others stay out."""
        lemmas = [
            Lemma("futurist", "derivation", "S", {"futuristid": 1}, set()),
            Lemma("vesilik", "derivation", "A", {"vesiliku": 40}, set()),
        ]
        chosen = exported(lemmas, self.MINE, reviewed={"futurist"})
        self.assertEqual([e.lemma for e in chosen], ["futurist"])

    def test_mine_noun_needs_its_verb_in_the_list(self):
        self.assertEqual(
            self._names(Lemma("blorgimine", "derivation", "S", {"blorgimine": 9}, set())), []
        )

    def test_agent_noun_in_ja_needs_one_article(self):
        """A player missed "kudeja" (spawner), which Wikipedia uses twice, in two forms."""
        self.assertEqual(
            self._names(
                Lemma("tantsija", "derivation", "S", {"tantsijad": 1, "tantsijate": 1}, set())
            ),
            ["tantsija"],
        )

    def test_agent_noun_needs_its_verb_in_the_list(self):
        self.assertEqual(
            self._names(
                Lemma("blorgija", "derivation", "S", {"blorgija": 9}, set()),
                Lemma("ja", "derivation", "S", {"ja": 9}, set()),
            ),
            [],
        )

    def test_a_compound_in_ja_is_counted_as_a_compound(self):
        """The rule for the plain nouns must not lower the threshold of the compounds."""
        lemma = Lemma("tantsija", "compound", "S", {"tantsija": 2}, set())
        self.assertEqual(self._names(lemma), [])

    def test_diminutive_of_a_known_noun(self):
        lemmas = [
            Lemma("lilleke", "derivation", "S", {"lilleke": 1}, set()),
            Lemma("lillekene", "derivation", "S", {"lillekesed": 1}, set()),
            Lemma("blorgike", "derivation", "S", {"blorgike": 9}, set()),
            Lemma("lilleke", "derivation", "A", {"lilleke": 9}, set()),
        ]
        chosen = exported(lemmas, {"lille"})
        self.assertEqual([(e.lemma, e.pos) for e in chosen], [("lilleke", "S"), ("lillekene", "S")])

    def test_degrees_of_a_known_adjective(self):
        """The lexicon states the genitive of an adjective: jäme, jämeda; tavaline, tavalise."""
        degrees = [
            ("jämedam", "C"),
            ("tavalisem", "C"),
            ("jämedaim", "U"),
            ("tavalisim", "U"),
            ("raskeim", "U"),
            ("põhjalikem", "U"),
            ("jämedamini", "D"),
        ]
        lemmas = [Lemma(word, "derivation", pos, {word: 1}, set()) for word, pos in degrees]
        adjectives = {"jäme", "jämeda", "tavaline", "tavalise", "raske", "põhjalik", "põhjaliku"}
        chosen = exported(lemmas, self.MINE, adjectives=adjectives)
        self.assertEqual([(e.lemma, e.pos) for e in chosen], degrees)

    def test_latin_names_are_no_degrees(self):
        """Vabamorf takes alpinum, the name of a species, for a comparative of alpinud."""
        lemmas = [
            Lemma("alpinum", "derivation", "C", {"alpinum": 28}, set()),
            Lemma("jämeti", "derivation", "D", {"jämeti": 9}, set()),
        ]
        self.assertEqual(exported(lemmas, {"alpinud"}, adjectives={"jäme", "jämeda"}), [])

    def test_other_derivations_stay_out(self):
        self.assertEqual(
            self._names(
                Lemma("sealine", "derivation", "A", {"sealine": 9}, set()),
                Lemma("kuusus", "derivation", "S", {"kuusus": 9}, set()),
                Lemma("ostnu", "derivation", "S", {"ostnu": 9}, set()),
            ),
            [],
        )


class TestReadAdjectives(unittest.TestCase):
    def test_the_parts_of_adjectives_and_not_of_pronouns_or_nouns(self):
        lines = [
            "0093|jäme jämeda jämedat!\\A\\.2!",
            "0093|kala kala!\\S\\.16!",
            "0093|oma oma!\\PA\\.16!",
        ]
        self.assertEqual(adjectives_of(lines), {"jäme", "jämeda", "jämedat"})


class TestReviewSample(unittest.TestCase):
    """A reviewed sheet is hours of somebody's work; a rebuild must not replace it."""

    ADMITTED = [f"sõna{i}" for i in range(500)]

    def test_new_sheet_is_sampled(self):
        self.assertEqual(len(review_sample(self.ADMITTED, [])), 100)

    def test_existing_sheet_keeps_its_lemmas(self):
        sheet = [{"form": "sõna7"}, {"form": "sõna3"}]
        self.assertEqual(review_sample(self.ADMITTED, sheet), ["sõna7", "sõna3"])

    def test_lemma_that_is_no_longer_admitted_leaves_the_sheet(self):
        sheet = [{"form": "sõna7"}, {"form": "kookosk"}]
        self.assertEqual(review_sample(self.ADMITTED, sheet), ["sõna7"])


class TestCitationWords(unittest.TestCase):
    def test_a_compound_with_a_citation_word_is_no_word(self):
        self.assertTrue(has_citation_word("jazz_muusik", {"jazz"}))
        self.assertTrue(has_citation_word("reggae_laul=ja", {"reggae"}))

    def test_letters_that_only_look_alike_do_not_count(self):
        """tops_müts is a hat with a tops, and topelt_toll has no top either."""
        self.assertFalse(has_citation_word("tops_müts", {"top"}))
        self.assertFalse(has_citation_word("topelt_toll", {"top"}))


class TestReadNames(unittest.TestCase):
    def test_names_that_the_lexicon_writes_in_lowercase_are_names_too(self):
        """fs_lex holds vahemere as an attribute; only our own list calls it a name."""
        with tempfile.TemporaryDirectory() as tmp:
            lexicon, attributes = os.path.join(tmp, "fs_lex"), os.path.join(tmp, "names.txt")
            with open(lexicon, "w", encoding="utf-8"):
                pass
            with open(attributes, "w", encoding="utf-8") as f:
                f.write("# names\nvahemere\n")
            self.assertEqual(read_names(lexicon, attributes), {"vahemere"})


class TestExport(unittest.TestCase):
    def test_writes_attested_compounds_only_with_provenance(self):
        lemmas = [
            Lemma("autokaupmees", "compound", "S", {"autokaupmees": 3}, {"autokaupmees"}),
            Lemma("eendteder", "compound", "S", {"eendteder": 2}, {"eendteder"}),
            Lemma("kuusus", "derivation", "S", {"kuusus": 9}, {"kuusus"}),
            Lemma("tantsuke", "derivation", "S", {"tantsuke": 1}, {"tantsuke"}),
            Lemma("jämedam", "derivation", "C", {"jämedam": 1}, {"jämedam"}),
            Lemma("tantsimine", "derivation", "S", {"tantsimine": 9}, {"tantsimine"}),
            Lemma("tantsija", "derivation", "S", {"tantsija": 1}, {"tantsija", "tantsijad"}),
            Lemma("futurist", "derivation", "S", {"futurist": 1}, {"futurist"}),
        ]
        meta = {"source": "etwiki-test\t3 articles"}
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "attested_forms.txt")
            with (
                mock.patch("tools.attested_compounds.read_lemmas", return_value=(lemmas, meta)),
                mock.patch(
                    "tools.attested_compounds._read_lines", return_value={"tantsima", "tantsu"}
                ),
                mock.patch("tools.attested_compounds.read_adjectives", return_value={"jämeda"}),
                mock.patch("tools.attested_compounds.read_names", return_value=set()),
                mock.patch(
                    "tools.attested_compounds.read_reviewed_derivations", return_value={"futurist"}
                ),
            ):
                export(out)
            with open(out, encoding="utf-8") as f:
                self.assertEqual(
                    f.read().split(),
                    [
                        *("autokaupmees", "futurist", "jämedam", "tantsija", "tantsijad"),
                        *("tantsimine", "tantsuke"),
                    ],
                )
            with open(os.path.join(tmp, "attested_forms.json"), encoding="utf-8") as f:
                written = json.load(f)
        self.assertEqual(written["source"], "etwiki-test\t3 articles")
        self.assertEqual(written["threshold_articles"], 3)
        self.assertEqual(
            written["lemmas"],
            {
                "compound": 1,
                "action noun": 1,
                "agent noun": 1,
                "diminutive": 1,
                "degree": 1,
                "reviewed": 1,
            },
        )
        self.assertEqual(written["forms"], 7)


if __name__ == "__main__":
    unittest.main()
