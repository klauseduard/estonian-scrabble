---
paths:
  - "data/**"
  - "tools/**"
  - "wordlist.py"
  - "game/forms.py"
---

# Rules for the word lists

`docs/lexicon.md` tells which file holds which words, and how to build the lists.

- A changed word list needs `tools.build_forms` too. Without it the game accepts the new words, but a tap shows no explanation and Vormimäng does not count their forms. Nothing reports this.
- Add a word only after a check in Sõnaveeb. That players approved it proves little.
- The word lists of the Institute of the Estonian Language (EKI) have no licence text. Do not copy them into this repository.
