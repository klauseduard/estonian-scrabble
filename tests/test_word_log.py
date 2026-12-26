"""Tests for the file of words that players wanted and the dictionary lacks."""

import datetime
import os
import tempfile
import unittest

from server.word_log import WordLog
from tools.refused_words import challenged, summarise


class TestWordLog(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "data", "words.tsv")

    def _lines(self):
        with open(self.path, encoding="utf-8") as f:
            return f.read().splitlines()

    def test_line_holds_the_day_the_outcome_and_the_word_only(self):
        WordLog(self.path).add("refused", ["riidepuu", "ks"])
        today = datetime.date.today().isoformat()
        self.assertEqual(self._lines(), [f"{today}\trefused\triidepuu", f"{today}\trefused\tks"])

    def test_nothing_is_written_without_a_path(self):
        WordLog(None).add("refused", ["riidepuu"])  # must not raise
        self.assertFalse(os.path.exists(self.path))

    def test_full_file_takes_no_more(self):
        log = WordLog(self.path, max_bytes=40)
        for _ in range(10):
            log.add("refused", ["riidepuu"])
        self.assertLess(os.path.getsize(self.path), 80)

    def test_unwritable_file_does_not_stop_the_game(self):
        os.makedirs(self.path)  # a folder where the file should be
        with self.assertLogs("server.word_log", level="WARNING"):
            WordLog(self.path).add("refused", ["riidepuu"])


class TestSummary(unittest.TestCase):
    def test_approved_words_come_first_then_the_most_refused(self):
        lines = [
            "2026-12-25\trefused\tks",
            "2026-12-25\trefused\triidepuu",
            "2026-12-26\trefused\triidepuu",
            "2026-12-26\trefused\tblorg",
            "2026-12-26\tapproved\tblorg",
        ]
        self.assertEqual(
            summarise(lines, known=lambda w: False),
            [("blorg", 1, 1), ("riidepuu", 2, 0), ("ks", 1, 0)],
        )

    def test_words_that_the_list_holds_by_now_are_left_out(self):
        lines = ["2026-12-25\trefused\triidepuu", "2026-12-25\trefused\tks"]
        self.assertEqual(summarise(lines, known=lambda w: w == "riidepuu"), [("ks", 1, 0)])

    def test_challenged_words_have_a_list_of_their_own(self):
        lines = [
            "2026-12-26\tchallenged\ttöökarule",
            "2026-12-26\tchallenged\tuigi",
            "2026-12-26\tchallenged\tuigi",
            "2026-12-26\tchallenged\tblorg",
            "2026-12-26\trefused\tks",
        ]
        self.assertEqual(summarise(lines, known=lambda w: False), [("ks", 1, 0)])
        self.assertEqual(
            challenged(lines, known=lambda w: w != "blorg"), [("uigi", 2), ("töökarule", 1)]
        )


if __name__ == "__main__":
    unittest.main()
