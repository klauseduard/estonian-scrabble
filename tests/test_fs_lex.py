"""Tests for the fs_lex parser and the shared word-form rules.

The fixture lines are copied verbatim from Vabamorf's fs_lex at the pinned
commit, so a test failure means the parser no longer reads the real format.
"""

import unittest

from tools.fs_lex import Entry, FsLexParseError, Kind, parse_line
from tools.word_forms import is_playable, with_clitic


class TestParseLine(unittest.TestCase):
    def test_compound_noun(self):
        entry = parse_line(r"lisa:0094|m<aan_t<ee!\S\.26+9!%ee>e[I%")
        self.assertEqual(entry, Entry("maantee", "S", Kind.NOMINAL, compound=True))

    def test_principal_parts_after_the_lemma_are_ignored(self):
        entry = parse_line(r"lisa:0901|j<alg_p<al]l j<alg_p<al]li j<alg_pal]li!\S\.22^E^!")
        self.assertEqual(entry.lemma, "jalgpall")

    def test_single_token_entry(self):
        self.assertEqual(parse_line(r"vvs:0093|t<ee!\S\.26!").lemma, "tee")

    def test_verb_lemma_gets_ma(self):
        entry = parse_line(r"vvsv:0093|tegele[MA tegel[DA!\V\.31!&&!\V\.27!")
        self.assertEqual(entry, Entry("tegelema", "V", Kind.VERB, compound=False))

    def test_irregular_verb_marker_is_stripped(self):
        line = r"vvsv:0093|**ole[MA <oll[A ole[B <ol[DUD ole[MATA!\V\.36! $b$<on"
        self.assertEqual(parse_line(line).lemma, "olema")

    def test_lemma_without_inflection_type_is_fixed(self):
        entry = parse_line(r"vvsm:0093|<aastati!\D\!")
        self.assertEqual(entry, Entry("aastati", "D", Kind.FIXED, compound=False))

    def test_plural_only_noun_uses_the_plural_nominative(self):
        entry = parse_line(r"vvs:0093|(anne) #<andme[D#!\S\.5.PL+9!")
        self.assertEqual(entry.lemma, "andmed")
        self.assertEqual(entry.kind, Kind.NOMINAL)

    def test_proper_noun_is_excluded(self):
        self.assertIsNone(parse_line(r"lisa:0094|<Aabel <Aabeli!\H\.2.SG+9!%i>e[I%"))

    def test_particle_verb_is_excluded(self):
        self.assertIsNone(parse_line(r"tesv:0902|maha=j<ahtu[MA!\V\.27!"))

    def test_fraction_is_excluded(self):
        self.assertIsNone(parse_line(r"voor:0405|1/2-fin<aal 1/2-fin<aali!\S\.22^E^+7!"))

    def test_empty_line_is_excluded(self):
        self.assertIsNone(parse_line("\n"))

    def test_line_without_separator_raises(self):
        with self.assertRaises(FsLexParseError):
            parse_line("garbage")

    def test_line_without_part_of_speech_raises(self):
        with self.assertRaises(FsLexParseError):
            parse_line("lisav:0919|**<eel_k<eet[MA <eel_k<eet[A")

    def test_negation_table_raises(self):
        with self.assertRaises(FsLexParseError):
            parse_line(r"tes:0902|--, --, --!\P\.2!")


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
