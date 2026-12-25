"""The help window lists every two-letter word, so it must agree with the word list."""

import os
import re
import unittest

from tools.word_forms import PLAYABLE
from wordlist import GeneratedWordList

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_FORMS = os.path.join(_REPO_ROOT, "dict", "generated_forms.txt")


@unittest.skipUnless(os.path.exists(_FORMS), "needs the generated word list")
class TestTwoLetterWords(unittest.TestCase):
    def test_help_lists_exactly_the_words_of_the_game(self):
        with open(os.path.join(_REPO_ROOT, "web", "index.html"), encoding="utf-8") as f:
            section = re.search(r'<details class="two-letter-words">.*?</details>', f.read(), re.S)
        listed = [
            word.lower()
            for entry in re.findall(r"<dd>(.*?)</dd>", section.group())
            for word in re.findall(r"\b[A-ZÕÄÖÜŠŽ]{2}\b", entry)
        ]
        words = GeneratedWordList()
        valid = {a + b for a in PLAYABLE for b in PLAYABLE if words.is_valid_word(a + b)}
        self.assertEqual(sorted(listed), sorted(valid))
        self.assertIn(f"tunneb {len(valid)} kahetähelist", section.group())


if __name__ == "__main__":
    unittest.main()
