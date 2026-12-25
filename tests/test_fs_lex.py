"""Tests for the fs_lex parser and the shared word-form rules.

The fixture lines are copied verbatim from Vabamorf's fs_lex at the pinned
commit, so a test failure means the parser no longer reads the real format.
"""

import unittest

from tools.fs_lex import Entry, FsLexParseError, Kind, parse_line, proper_noun
from tools.word_forms import is_playable, with_clitic


class TestParseLine(unittest.TestCase):
    def test_compound_noun(self):
        (entry,) = parse_line(r"lisa:0094|m<aan_t<ee!\S\.26+9!%ee>e[I%")
        self.assertEqual(entry, Entry("maantee", "S", Kind.NOMINAL, compound=True))

    def test_principal_parts_after_the_lemma_are_ignored(self):
        (entry,) = parse_line(r"lisa:0901|j<alg_p<al]l j<alg_p<al]li j<alg_pal]li!\S\.22^E^!")
        self.assertEqual(entry.lemma, "jalgpall")

    def test_single_token_entry(self):
        self.assertEqual(parse_line(r"vvs:0093|t<ee!\S\.26!")[0].lemma, "tee")

    def test_verb_lemma_gets_ma(self):
        (entry,) = parse_line(r"vvsv:0093|tegele[MA tegel[DA!\V\.31!&&!\V\.27!")
        self.assertEqual(entry, Entry("tegelema", "V", Kind.VERB, compound=False))

    def test_irregular_verb_marker_is_stripped(self):
        line = r"vvsv:0093|**ole[MA <oll[A ole[B <ol[DUD ole[MATA!\V\.36! $b$<on"
        self.assertEqual(parse_line(line)[0].lemma, "olema")

    def test_lemma_without_inflection_type_is_fixed(self):
        (entry,) = parse_line(r"vvsm:0093|<aastati!\D\!")
        self.assertEqual(entry, Entry("aastati", "D", Kind.FIXED, compound=False))

    def test_plural_only_noun_uses_the_plural_nominative(self):
        (entry,) = parse_line(r"vvs:0093|(anne) #<andme[D#!\S\.5.PL+9!")
        self.assertEqual(entry.lemma, "andmed")
        self.assertEqual(entry.kind, Kind.NOMINAL)

    def test_plural_only_noun_marked_on_the_lemma_keeps_its_ending(self):
        (entry,) = parse_line(r"vvs:0093|r<õuge[D!\S\.1.PL+9!")
        self.assertEqual(entry.lemma, "rõuged")
        self.assertEqual(entry.kind, Kind.NOMINAL)

    def test_plural_ending_inside_a_later_part_does_not_change_the_lemma(self):
        (entry,) = parse_line(r"vvs:0093|r<õugeline r<õugelise r<õugelis[T!\A\.12^I^+7!")
        self.assertEqual(entry.lemma, "rõugeline")

    def test_principal_parts_are_kept_without_markup(self):
        (entry,) = parse_line(r"nosp:1019|b<urks b<urksi burksi!\S\.22^E^+7!")
        self.assertEqual(entry.parts, ("burks", "burksi", "burksi"))
        self.assertEqual(entry.inflection, 22)

    def test_proper_noun_is_excluded(self):
        self.assertEqual(parse_line(r"lisa:0094|<Aabel <Aabeli!\H\.2.SG+9!%i>e[I%"), [])

    def test_particle_verb_is_excluded(self):
        self.assertEqual(parse_line(r"tesv:0902|maha=j<ahtu[MA!\V\.27!"), [])

    def test_fraction_is_excluded(self):
        self.assertEqual(parse_line(r"voor:0405|1/2-fin<aal 1/2-fin<aali!\S\.22^E^+7!"), [])

    def test_empty_line_is_excluded(self):
        self.assertEqual(parse_line("\n"), [])

    def test_line_without_separator_raises(self):
        with self.assertRaises(FsLexParseError):
            parse_line("garbage")

    def test_line_without_part_of_speech_raises(self):
        with self.assertRaises(FsLexParseError):
            parse_line("lisav:0919|**<eel_k<eet[MA <eel_k<eet[A")

    def test_table_without_forms_raises(self):
        with self.assertRaises(FsLexParseError):
            parse_line("tes:0902|--, --, --, --,")

    def test_negation_table_gives_each_form(self):
        line = "vvsv:0093|**-- -- --  $neg o$ära $neg ge$är[GE $neg gem$är[GEM $neg gu$är[GU"
        self.assertEqual([e.lemma for e in parse_line(line)], ["ära", "ärge", "ärgem", "ärgu"])
        self.assertTrue(all(e.kind is Kind.FIXED for e in parse_line(line)))

    def test_pronoun_table_gives_each_form(self):
        line = "lisa:0093|--, ise_enese & ise_<enda, ise_ennas[T & ise_<end,!\\P\\.0!"
        self.assertEqual(
            [e.lemma for e in parse_line(line)], ["iseenese", "iseenda", "iseennast", "iseend"]
        )

    def test_table_of_hyphenated_pairs_gives_nothing(self):
        line = "tes:0902|--, --, aja_lehed-aja_kirja[D, aja_l<ehtede-aja_k<irja[DE,"
        self.assertEqual(parse_line(line), [])

    def test_genitive_only_lemma(self):
        (entry,) = parse_line(r"lisa:0093|$sg_g$ mõlema!\P\.2+9! **$SG.N$: --")
        self.assertEqual(entry, Entry("mõlema", "P", Kind.NOMINAL, compound=False))

    def test_single_defective_form(self):
        (entry,) = parse_line(r"vvs:0093|#kuulukse#!\V\!")
        self.assertEqual(entry, Entry("kuulukse", "V", Kind.FIXED, compound=False))

    def test_verb_tag_without_backslashes(self):
        line = "lisav:0919|**s<un]d_l<iit[MA s<un]d_l<iit[A s<un]d_liida[B !V.34!"
        self.assertEqual(parse_line(line)[0].lemma, "sundliitma")

    def test_apostrophe_is_excluded(self):
        self.assertEqual(parse_line(r"lisam:1019|see’p!\D\!"), [])


class TestProperNoun(unittest.TestCase):
    def test_proper_noun_is_named_in_lowercase(self):
        self.assertEqual(proper_noun(r"lisa:0094|Saksa_m<aa!\H\.26.SG!"), "saksamaa")

    def test_other_entries_are_none(self):
        self.assertIsNone(proper_noun(r"lisa:0094|saksa_m<aa!\Gn\!"))
        self.assertIsNone(proper_noun(""))


class TestExpectedForms(unittest.TestCase):
    """What the lexicon line itself says, to check a guessed paradigm against."""

    def _expected(self, line):
        (entry,) = parse_line(line)
        return entry.expected_forms()

    def test_strong_and_weak_stem(self):
        line = r"nosp:0919|d<iil d<iili diili!\Sn\.22^E^!"
        self.assertEqual(self._expected(line), {"sg g": "diili", "sg p": "diili"})

    def test_genitive_on_the_line(self):
        line = r"nosp:0919|läpakas läpaka!\S\.2+9!"
        self.assertEqual(self._expected(line), {"sg g": "läpaka", "sg p": "läpakat"})

    def test_genitive_equal_to_the_lemma(self):
        line = r"nosp:1019|resto!\S\.16!"
        self.assertEqual(self._expected(line), {"sg g": "resto", "sg p": "restot"})

    def test_partitive_on_the_line(self):
        line = r"nosp:1019|niisuke niisukese niisukes[T!\P\.12^I^+7!"
        self.assertEqual(self._expected(line), {"sg g": "niisukese", "sg p": "niisukest"})

    def test_verb(self):
        line = r"nospv:1019|br<on]ni[MA bron]ni[B!\V\.28!"
        self.assertEqual(self._expected(line), {"b": "bronnib"})
        self.assertEqual(self._expected(r"nospv:0919|n<aase[MA!\V\.27!"), {"b": "naaseb"})

    def test_inflection_type_without_a_rule_expects_nothing(self):
        self.assertIsNone(self._expected(r"nosp:1019|iba!\Sn\.17!"))


class TestWordForms(unittest.TestCase):
    def test_clitic_after_a_vowel_or_sonorant_is_gi(self):
        self.assertEqual(with_clitic("raudtee"), "raudteegi")
        self.assertEqual(with_clitic("jalgpall"), "jalgpallgi")
        self.assertEqual(with_clitic("teeme"), "teemegi")

    def test_clitic_after_a_voiceless_letter_is_ki(self):
        self.assertEqual(with_clitic("kass"), "kasski")
        self.assertEqual(with_clitic("teevad"), "teevadki")
        self.assertEqual(with_clitic("teeb"), "teebki")

    def test_playable_form(self):
        self.assertTrue(is_playable("maantee", set()))

    def test_unplayable_forms(self):
        self.assertFalse(is_playable("a", set()))  # too short
        self.assertFalse(is_playable("rock-and-roll", set()))  # hyphen
        self.assertFalse(is_playable("tk", set()))  # no vowel
        self.assertFalse(is_playable("c" + "a" * 4, set()))  # c is not a tile
        self.assertFalse(is_playable("a" * 16, set()))  # longer than the board

    def test_blocked_form(self):
        self.assertFalse(is_playable("öis", {"öis"}))


if __name__ == "__main__":
    unittest.main()
