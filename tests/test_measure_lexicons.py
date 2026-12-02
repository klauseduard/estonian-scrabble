"""Tests for the pure parts of tools/measure_lexicons.py."""

import collections
import os
import tempfile
import unittest

from tools.measure_lexicons import (
    COLUMNS,
    coverage,
    merge_verdicts,
    read_corpus,
    read_sheet,
    sample,
    tokenize,
    verdict_share,
    write_sheet,
)


def _row(form, verdict="", note=""):
    row = dict.fromkeys(COLUMNS, "")
    row.update(form=form, verdict=verdict, note=note)
    return row


class TestTokenize(unittest.TestCase):
    def test_counts_lowercase_playable_words(self):
        counts = tokenize(["ema ja tütar , ema läheb .\n"])
        self.assertEqual(counts, collections.Counter({"ema": 2, "ja": 1, "tütar": 1, "läheb": 1}))

    def test_capitalised_word_inside_a_sentence_is_skipped(self):
        self.assertNotIn("jüri", tokenize(["ja siis tuli Jüri koju .\n"]))

    def test_sentence_initial_word_counts_when_also_written_in_lowercase(self):
        counts = tokenize(["Siis tuli ta .\n", "ja siis läks .\n"])
        self.assertEqual(counts["siis"], 2)

    def test_sentence_initial_name_is_skipped(self):
        self.assertNotIn("jüri", tokenize(["Jüri tuli koju .\n"]))

    def test_word_after_a_colon_or_quote_starts_a_sentence(self):
        counts = tokenize(['ta ütles : " Tule siia .\n', "tule ka .\n"])
        self.assertEqual(counts["tule"], 2)

    def test_unplayable_tokens_are_dropped(self):
        self.assertEqual(tokenize(["1998 , nt x-telg café .\n"]), collections.Counter())


class TestReadCorpus(unittest.TestCase):
    def test_undecodable_file_names_the_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "bad.txt")
            with open(path, "wb") as f:
                f.write("tütar\n".encode("latin-1"))
            with self.assertRaises(SystemExit) as ctx:
                read_corpus([folder], "utf-8")
        self.assertIn("bad.txt", str(ctx.exception))

    def test_empty_folder_is_an_error(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(SystemExit):
                read_corpus([folder], "utf-8")


class TestCoverage(unittest.TestCase):
    def test_type_and_token_shares(self):
        counts = collections.Counter({"ema": 3, "xyz": 1})
        self.assertEqual(coverage(counts, lambda w: w == "ema"), (0.5, 0.75))


class TestSample(unittest.TestCase):
    def test_same_key_gives_same_rows(self):
        items = {f"w{i}" for i in range(1000)}
        self.assertEqual(sample(items, 10, "k"), sample(set(sorted(items)), 10, "k"))

    def test_different_keys_give_different_rows(self):
        items = {f"w{i}" for i in range(1000)}
        self.assertNotEqual(sample(items, 10, "a"), sample(items, 10, "b"))

    def test_small_population_is_returned_whole(self):
        self.assertEqual(sample({"b", "a"}, 10, "k"), ["a", "b"])


class TestVerdicts(unittest.TestCase):
    def test_verdicts_carry_over_by_form(self):
        merged, dropped = merge_verdicts(
            [_row("maja"), _row("kass")], [_row("kass", "word", "loom"), _row("maja")]
        )
        self.assertEqual(
            [(r["form"], r["verdict"]) for r in merged], [("maja", ""), ("kass", "word")]
        )
        self.assertEqual(merged[1]["note"], "loom")
        self.assertEqual(dropped, [])

    def test_reviewed_rows_that_left_the_sample_are_returned(self):
        _merged, dropped = merge_verdicts([_row("maja")], [_row("tköis", "non-word")])
        self.assertEqual([r["form"] for r in dropped], ["tköis"])

    def test_write_sheet_keeps_dropped_reviews_in_a_side_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "sheet.csv")
            write_sheet(path, [_row("tköis")])
            rows = read_sheet(path)
            rows[0]["verdict"] = "non-word"
            write_sheet(path, rows)  # a reviewer's edit, saved as CSV
            with self.assertLogs("tools.measure_lexicons", level="WARNING"):
                write_sheet(path, [_row("maja")])
            self.assertEqual(read_sheet(path)[0]["form"], "maja")
            dropped = read_sheet(os.path.join(folder, "sheet.dropped.csv"))
        self.assertEqual([(r["form"], r["verdict"]) for r in dropped], [("tköis", "non-word")])

    def test_verdict_share_ignores_unsure_and_empty(self):
        rows = [_row("a", "word"), _row("b", "word"), _row("c", "non-word"), _row("d", "unsure")]
        rows.append(_row("e"))
        n, share, low, high = verdict_share(rows)
        self.assertEqual(n, 3)
        self.assertAlmostEqual(share, 2 / 3)
        self.assertLess(low, share)
        self.assertGreater(high, share)

    def test_verdict_share_interval_has_width_at_zero(self):
        rows = [_row(f"w{i}", "non-word") for i in range(99)]
        n, share, low, high = verdict_share(rows)
        self.assertEqual((n, share, low), (99, 0.0, 0.0))
        self.assertAlmostEqual(high, 0.0373, places=3)

    def test_verdict_share_without_reviews(self):
        self.assertIsNone(verdict_share([_row("a")]))


if __name__ == "__main__":
    unittest.main()


class TestImportVerdicts(unittest.TestCase):
    def test_exported_documents_update_the_matching_rows(self):
        import json

        from tools.import_verdicts import apply_verdicts, read_export

        with tempfile.TemporaryDirectory() as out, tempfile.TemporaryDirectory() as export:
            write_sheet(os.path.join(out, "generated_only.csv"), [_row("maja"), _row("tköis")])
            docs = {
                "a.json": {"sheet": "generated_only", "form": "tköis", "verdict": "non-word"},
                "b.json": {"data": {"sheet": "generated_only", "form": "gone", "verdict": "word"}},
            }
            for name, body in docs.items():
                with open(os.path.join(export, name), "w", encoding="utf-8") as f:
                    json.dump(body, f)
            updated, unmatched = apply_verdicts(read_export(export), out)
            rows = read_sheet(os.path.join(out, "generated_only.csv"))
        self.assertEqual(updated, 1)
        self.assertEqual(unmatched, [("generated_only", "gone")])
        self.assertEqual([r["verdict"] for r in rows], ["", "non-word"])

    def test_unknown_verdict_is_rejected(self):
        import json

        from tools.import_verdicts import read_export

        with tempfile.TemporaryDirectory() as export:
            with open(os.path.join(export, "a.json"), "w", encoding="utf-8") as f:
                json.dump({"sheet": "s", "form": "f", "verdict": "maybe"}, f)
            with self.assertRaises(ValueError):
                read_export(export)
