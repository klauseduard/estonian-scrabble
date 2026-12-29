"""Tests for the file of words that players wanted and the dictionary lacks."""

import datetime
import os
import tempfile
import unittest

from server.word_log import Word, WordLog, report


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


class TestReport(unittest.TestCase):
    ENTRIES = [
        ("2026-12-25", "refused", "ks"),
        ("2026-12-25", "refused", "riidepuu"),
        ("2026-12-27", "refused", "riidepuu"),
        ("2026-12-26", "refused", "blorg"),
        ("2026-12-26", "approved", "blorg"),
    ]

    def test_approved_words_come_first_then_the_most_refused(self):
        self.assertEqual(
            report(self.ENTRIES, known=lambda w: False).wanted,
            [
                Word("blorg", refused=1, approved=1, last="2026-12-26"),
                Word("riidepuu", refused=2, last="2026-12-27"),
                Word("ks", refused=1, last="2026-12-25"),
            ],
        )

    def test_words_that_the_list_holds_by_now_stand_apart(self):
        found = report(self.ENTRIES, known=lambda w: w in ("riidepuu", "ks"))
        self.assertEqual([word.word for word in found.wanted], ["blorg"])
        self.assertEqual(found.settled, ["ks", "riidepuu"])

    def test_challenged_words_have_a_list_of_their_own(self):
        entries = [
            ("2026-12-26", "challenged", "töökarule"),
            ("2026-12-26", "challenged", "uigi"),
            ("2026-12-27", "challenged", "uigi"),
            ("2026-12-26", "challenged", "blorg"),
            ("2026-12-26", "refused", "ks"),
        ]
        found = report(entries, known=lambda w: w not in ("blorg", "ks"))
        self.assertEqual(
            found.disputed,
            [
                Word("uigi", challenged=2, last="2026-12-27"),
                Word("töökarule", challenged=1, last="2026-12-26"),
            ],
        )
        self.assertEqual([word.word for word in found.wanted], ["ks"])

    def test_the_file_is_read_back_and_a_broken_line_does_not_matter(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "words.tsv")
            WordLog(path).add("refused", ["riidepuu"])
            today = datetime.date.today().isoformat()
            inside_a_letter = f"{today}\trefused\tsõ".encode()[:-1]
            for broken in (b"2026-12-2", inside_a_letter):  # the disk was full
                with self.subTest(broken=broken):
                    with open(path, "ab") as f:
                        f.write(broken + b"\n")
                    self.assertEqual(WordLog(path).read(), [(today, "refused", "riidepuu")])

    def test_without_a_file_there_is_nothing_to_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(WordLog(os.path.join(tmp, "words.tsv")).read(), [])
        self.assertEqual(WordLog(None).read(), [])


if __name__ == "__main__":
    unittest.main()
