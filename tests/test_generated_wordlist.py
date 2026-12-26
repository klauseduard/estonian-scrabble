"""Tests for the generated-lexicon validator, its DAWG build and the factory."""

import os
import tempfile
import unittest
from unittest import mock

import wordlist
from tools.build_dawg import _load_clitic_words, build_dawg, dawg_stale, read_generated_forms
from tools.word_forms import is_playable
from wordlist import DictionaryUnavailableError, GeneratedWordList, make_wordlist

FORMS = ["maantee", "maanteed", "maanteid", "kass", "kassid", "teeb", "on", "tk", "öis"]
FORMS += ["midagi", "jaki"]
# midagi already ends in the clitic; jaki is a genitive and takes one.
NO_CLITIC = ["midagi"]


class GeneratedListTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dict_dir = self._tmp.name
        self.forms_file = os.path.join(self.dict_dir, "generated_forms.txt")
        with open(self.forms_file, "w", encoding="utf-8") as f:
            f.writelines(form + "\n" for form in sorted(FORMS))
        self.no_clitic_file = os.path.join(self.dict_dir, "generated_no_clitic.txt")
        with open(self.no_clitic_file, "w", encoding="utf-8") as f:
            f.writelines(form + "\n" for form in NO_CLITIC)
        # Pin what comes from data/, so that the test does not depend on it.
        for name, value in (("_load_blocked", {"öis"}), ("_load_clitic_words", {"ühtegi"})):
            patcher = mock.patch(f"tools.build_dawg.{name}", return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def tearDown(self):
        self._tmp.cleanup()


class TestReadGeneratedForms(GeneratedListTestCase):
    def test_clitic_forms_are_added(self):
        words = read_generated_forms(self.forms_file, clitics=True)
        self.assertIn("maanteegi", words)
        self.assertIn("kasski", words)
        self.assertIn("teebki", words)

    def test_form_that_already_has_a_clitic_gets_no_second_one(self):
        words = read_generated_forms(self.forms_file, clitics=True)
        self.assertIn("midagi", words)
        self.assertNotIn("midagigi", words)
        self.assertIn("jakigi", words)

    def test_doubled_clitic_stops_the_build(self):
        with open(self.no_clitic_file, "w", encoding="utf-8"):
            pass  # an empty list lets midagigi through
        with self.assertRaises(ValueError):
            read_generated_forms(self.forms_file, clitics=True)

    def test_clitics_require_the_no_clitic_list(self):
        os.remove(self.no_clitic_file)
        with self.assertRaises(FileNotFoundError):
            read_generated_forms(self.forms_file, clitics=True)

    def test_no_clitics(self):
        words = read_generated_forms(self.forms_file, clitics=False)
        self.assertNotIn("maanteegi", words)
        self.assertIn("maantee", words)

    def test_filters_are_reapplied(self):
        words = read_generated_forms(self.forms_file, clitics=False, blocked={"öis"})
        self.assertNotIn("tk", words)
        self.assertNotIn("öis", words)


class TestGeneratedWordList(GeneratedListTestCase):
    def test_accepts_listed_forms_without_the_clitic(self):
        """kassidki is no word of its own, but midagi is."""
        wl = GeneratedWordList(self.dict_dir)
        self.assertTrue(wl.is_valid_word("maanteid"))
        self.assertTrue(wl.is_valid_word("midagi"))
        self.assertFalse(wl.is_valid_word("kassidki"))
        self.assertFalse(wl.is_valid_word("teebki"))

    def test_rejects_unlisted_forms(self):
        wl = GeneratedWordList(self.dict_dir)
        self.assertFalse(wl.is_valid_word("maanteeb"))
        self.assertFalse(wl.is_valid_word("öis"))
        self.assertFalse(wl.is_valid_word("tk"))

    def test_board_words_are_lowercased(self):
        self.assertTrue(GeneratedWordList(self.dict_dir).is_valid_word("MAANTEE"))

    def test_humans_and_ai_share_one_list(self):
        wl = GeneratedWordList(self.dict_dir)
        self.assertIs(wl.strict, wl)
        self.assertTrue(wl.strict.dawg.is_word("kassid"))

    def test_missing_forms_file_raises_and_names_the_build(self):
        os.remove(self.forms_file)
        with self.assertRaises(DictionaryUnavailableError) as ctx:
            GeneratedWordList(self.dict_dir)
        self.assertIn("tools.build_wordlist", str(ctx.exception))

    def test_words_of_their_own_come_from_the_data_file(self):
        self.assertTrue(GeneratedWordList(self.dict_dir).is_valid_word("ühtegi"))

    def test_game_does_not_need_the_no_clitic_list(self):
        os.remove(self.no_clitic_file)
        self.assertTrue(GeneratedWordList(self.dict_dir).is_valid_word("maantee"))

    def test_clitics_come_back_with_the_switch(self):
        build_dawg(self.dict_dir, source="generated", clitics=True)
        self.assertTrue(GeneratedWordList(self.dict_dir).is_valid_word("kassidki"))

    def test_dawg_is_built_when_missing_and_reused_after(self):
        self.assertTrue(dawg_stale(self.dict_dir, source="generated"))
        GeneratedWordList(self.dict_dir)
        self.assertFalse(dawg_stale(self.dict_dir, source="generated"))
        with mock.patch("tools.build_dawg.build_dawg") as rebuild:
            GeneratedWordList(self.dict_dir)
        rebuild.assert_not_called()

    def test_unreadable_dawg_raises(self):
        path = build_dawg(self.dict_dir, source="generated")
        with open(path, "wb") as f:
            f.write(b"not a marshal file")
        with self.assertRaises(DictionaryUnavailableError):
            GeneratedWordList(self.dict_dir)


class TestCliticWords(unittest.TestCase):
    def test_file_holds_words_and_no_comments(self):
        words = _load_clitic_words()
        self.assertIn("ühelegi", words)
        self.assertIn("nõndagi", words)
        self.assertTrue(
            all(w.endswith(("gi", "ki")) and is_playable(w, frozenset()) for w in words)
        )


class TestAttestedForms(GeneratedListTestCase):
    def _write_attested(self, forms):
        path = os.path.join(self.dict_dir, "attested_forms.txt")
        with open(path, "w", encoding="utf-8") as f:
            f.writelines(form + "\n" for form in forms)
        return path

    def test_attested_forms_join_the_list(self):
        self._write_attested(["autokaupmees", "autokaupmehed"])
        wl = GeneratedWordList(self.dict_dir)
        self.assertTrue(wl.is_valid_word("autokaupmees"))
        self.assertFalse(wl.is_valid_word("autokaupmehedki"))
        self.assertTrue(wl.is_valid_word("maantee"))

    def test_attested_forms_pass_the_same_filters(self):
        self._write_attested(["öis", "midagi"])
        wl = GeneratedWordList(self.dict_dir)
        self.assertFalse(wl.is_valid_word("öis"))
        self.assertFalse(wl.is_valid_word("midagigi"))

    def test_list_without_attested_file_holds_the_generated_forms(self):
        wl = GeneratedWordList(self.dict_dir)
        self.assertTrue(wl.is_valid_word("maantee"))
        self.assertFalse(wl.is_valid_word("autokaupmees"))

    def test_new_attested_file_makes_the_dawg_stale(self):
        path = build_dawg(self.dict_dir, source="generated")
        built = os.path.getmtime(path)
        attested = self._write_attested(["autokaupmees"])
        os.utime(attested, (built + 10, built + 10))
        self.assertTrue(dawg_stale(self.dict_dir, source="generated"))


class TestMakeWordlist(unittest.TestCase):
    def setUp(self):
        self.hunspell = mock.Mock(name="WordList")
        self.generated = mock.Mock(name="GeneratedWordList")
        patcher = mock.patch.dict(
            wordlist._LEXICONS, {"hunspell": self.hunspell, "generated": self.generated}
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def _make(self, env):
        with mock.patch.dict(os.environ, env, clear=False):
            if not env:
                os.environ.pop(wordlist.LEXICON_ENV, None)
            return make_wordlist()

    def test_default_is_hunspell(self):
        self.assertIs(self._make({}), self.hunspell.return_value)

    def test_generated(self):
        self.assertIs(self._make({"SCRABBLE_LEXICON": "generated"}), self.generated.return_value)

    def test_value_is_case_insensitive(self):
        self.assertIs(self._make({"SCRABBLE_LEXICON": " Hunspell "}), self.hunspell.return_value)

    def test_unknown_value_raises(self):
        with self.assertRaises(ValueError) as ctx:
            self._make({"SCRABBLE_LEXICON": "ekilex"})
        self.assertIn("generated", str(ctx.exception))
        self.hunspell.assert_not_called()


if __name__ == "__main__":
    unittest.main()
