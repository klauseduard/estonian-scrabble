# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Estonian Scrabble — a Python/Pygame implementation of Scrabble adapted for the Estonian language, with full support for Estonian special characters (õ, ä, ö, ü, š, ž).

## Commands

```bash
# Install dependencies (creates .venv from uv.lock)
uv sync

# Run the game
uv run python main.py

# Run all tests
python3 -m unittest discover tests

# Run a specific test file
python3 -m unittest tests/test_word_validator.py

# Run with verbose output
python3 -m unittest -v tests/test_word_validator.py
```

## Architecture

```
User Input → main.py (ScrabbleUI) → GameState (game/state.py)
                                         ↓
                       WordValidator (game/word_validator.py) → WordList (wordlist.py)
                                         ↓
                       UI Components (ui/components.py) render results
```

- **`game/state.py`** — `GameState` manages the 15×15 board, 2–4 players, tile bag, placement, scoring (with bingo bonus, end-game adjustment), blank tile designations, tile exchange, and consecutive-pass game-over detection. `Player` holds name, score, and rack.
- **`game/word_validator.py`** — `WordValidator` detects words formed by placed tiles, validates against the dictionary, enforces placement rules (center square on first move, connectivity, continuous line).
- **`wordlist.py`** — `WordList` uses the official LibreOffice Estonian Hunspell dictionary (et_EE) via the `spylls` library for full morphological word validation, supporting all inflected forms. Dictionary files are downloaded on first run, then patched for Scrabble by `tools/patch_dictionary.py` (strips the compound flag from vowelless abbreviation entries that let garbage compounds like "tköis" validate — issue #32). `data/extra_words.txt` (allowlist with inflection model words) and `data/blocked_words.txt` (blocklist) tune validation without touching code. `WordList().strict` (no compounds) validates AI moves and exposes a `dawg` for move generation, built by `tools/build_dawg.py` (~30 s, cached in dict/).
- **Generated lexicon** — With `SCRABBLE_LEXICON=generated`, `make_wordlist()` returns `GeneratedWordList`. It validates humans and the AI against one DAWG: every form that Vabamorf generates for the lemmas of its lexicon `fs_lex`, the forms of the compounds that Estonian Wikipedia attests in at least 3 articles, and of the regular derivations that it attests at all and whose base is in the list: nouns in -mine and -ja, diminutives in -ke and -kene, and the degrees of adjectives (`dict/attested_forms.txt`). The -gi/-ki clitic forms of all these stay out (kasski, onadki). Words of their own stay in: keegi and midagi are lemmas, and `data/clitic_words.txt` lists what fs_lex lacks (ühtegi, raasugi); `tools/build_dawg.py --clitics` would add the forms. Where the synthesizer returns no forms for an fs_lex entry, the build accepts a guessed paradigm only if it reproduces the stems on the entry's own line; the rest take their paradigm from a model word in `data/model_words.txt` ("laup kaup"). Names stay out: proper nouns, and the attributes that fs_lex also lists in lowercase but Wikipedia writes with a capital (jalta, moskva; `data/name_attributes.txt`, written by `tools/name_attributes.py`). The code default stays `hunspell`, because a fresh clone lacks the generated files; the Docker image sets `generated`. Build the files with `uv run --python 3.12 --isolated --no-dev --with estnltk==1.7.5 python -m tools.build_wordlist` (EstNLTK is a build-time dependency only) and `python -m tools.attested_compounds export` (which needs the earlier stages of that tool and the dump in the gitignored `corpus/etwiki/`), then `python -m tools.build_dawg --source generated`. Without `attested_forms.txt` the list holds the fs_lex forms only. `docker build` copies `generated_forms.txt`, `generated_no_clitic.txt`, `attested_forms.txt` and `forms.marshal` from `dict/`, so copy them to the server's checkout before building there. `tools/measure_lexicons.py` compares the lexicons and writes review sheets to `measurements/`; `tools/attested_compounds.py` measures what the attested compounds add, in `measurements/attested.md`. Reviewers enter verdicts on a published page that `tools/render_measurements.py` renders, and `tools/import_verdicts.py` copies them back into the CSV sheets; the design is in `docs/superpowers/specs/2026-11-28-generated-lexicon-design.md`.
- **What a word is a form of** — `game/forms.py` tells every reading of a form: its lemma and Vabamorf's code of the form (väil: *väil* sg n, *väi* sg ad). It never chooses one. `tools/build_forms.py` writes `dict/forms.marshal` from the lemmas of the word list (needs EstNLTK and `corpus/etwiki/lemmas.tsv`, about two minutes; run it again whenever the word list changes, and before `docker build`). The server adds the readings to the words of a played move, and a tap on a word in the page shows them on a slip (`web/js/slip.js`; the names of the forms are in `web/js/forms.js`). There is no address to ask for a word that nobody has played. Without the file the classic game goes on, and the words are only links to Sõnaveeb.
- **Form game (Vormimäng)** — A second kind of game, chosen by whoever creates the room (`create_room` with `kind` "forms"); without it nothing differs from classic Scrabble, and `tests/classic_game.json` guards that. `game/form_card.py` holds the rules and all their numbers. The letters F, Š, Z and Ž lie beside the board as a common supply (one in a move). Two cards are common to all players: one with a field for each of the 14 cases, one for 14 forms of the verb (`VERB_FIELDS` in `game/forms.py`). In a low or upright window a button opens them (`web/css/card.css`). Each field can be claimed once in a game, by whoever comes first (`GameState.form_card` holds the claims of both). `GameState(form_index=...)` switches the game on. No rack ever holds a foreign letter in it, so a tile of the supply on the board is recognised by its letter. The numbers in `web/js/constants.js` repeat those of the game, and a test compares them. `python -m tools.simulate_games` lets computers play each other and measures what the rules do.
- **Doomino** — The third kind of game (`kind` "domino"). `game/domino.py` holds the set and all its numbers: 24 tiles with the most frequent pairs of letters in Estonian words, half of them lying and half standing by chance, and 50 single tiles without F, Š, Z and Ž. A tile is a string on the rack and in the bag: "a", "-st" (lies) or "|st" (stands). A rack holds two pairs of each direction and five single tiles, and `GameState._fill_rack` replaces each tile by one of its sort. The 50 points come for eight letters in one move. `current_pairs` and `laid_pairs` keep the pairs on the board, so that a tap on either half takes the whole pair back. The computer finds the moves of a rack with pairs in `game/domino_moves.py`, a search apart from the one in `game/ai_player.py`, so the classic game cannot change with it. In the page: `web/js/pairs.js`, `web/js/rack.js` (the layout in `PLACES`) and `web/css/domino.css`.
- **The last move until it is settled** — `server/open_move.py`. `Room.open_move` is one object or None: who made the move, the state before it (`GameState.snapshot()`), whose approval a word outside the dictionary still needs, and who challenges it. While it waits for an answer (`Room.game_waits`), nobody plays, no computer moves and no time runs; `_game_on_turn` in `server/app.py` refuses the action. The wait ends after a minute, and each player can challenge a word of the dictionary once. Only the challenger may play on, which gives the challenge up. A handler calls `_settle_last_move` once its action has succeeded, so that a refused action leaves no trace, and sends messages only after the state has changed completely: other messages and timers run at each `await`. Players are told apart by their seats, never by names.
- **Refused words** — With `SCRABBLE_WORD_LOG=<file>`, the server appends each word that the dictionary refused, that all players approved, or that a player challenged in a move of the computer: day, outcome and word, never a name or a room code (`server/word_log.py`). Without the variable it writes nothing. The page `/admin` ranks the words that the list still lacks, and so does `python -m tools.refused_words <file>`; put the good ones into `data/model_words.txt`. Both also list the challenged words; the bad ones belong into `data/blocked_words.txt`.
- **Page for the person who runs the server** — `server/admin.py` serves `/admin`: every room with the names of its players, its age, the last move and whether anybody is still there, and below them the words that players missed. It is off until `SCRABBLE_ADMIN_PASSWORD` is set, and opens with that password and any user name. `/stats` stays open and holds numbers only; the deployment waits there for `players_connected` 0.
- **`game/ai_player.py` + `game/dawg.py`** — AI move generation: Appel & Jacobson-style traversal of a DAWG built from all ~10.7M strict-dictionary forms (issue #40); exhaustive and instant, includes bingos and blank plays. Falls back to budgeted brute force when no DAWG is available (mock wordlists in tests). Modes: "easy" picks a mid-percentile move, "strong" the heuristic best.
- **`ui/components.py`** — Pygame UI components: `Board`, `Tile` (with point value subscripts), `Rack`, `Button`, `ScoreDisplay`.
- **`ui/language.py`** — `LanguageManager` singleton for Estonian/English i18n with Estonian fallback for missing keys.
- **`main.py`** — `ScrabbleUI` runs the Pygame event loop, handles drag-and-drop tile placement and rack reordering, blank tile letter selection dialog, turn transition screen, score preview, game-over screen with score breakdown, and player count selection.
- **`game/constants.py`** — Official Estonian Scrabble letter distribution (100 letters + 2 blanks = 102 tiles), premium square positions.

## Code Style

Enforced by ruff and Black — `pyproject.toml` is the source of truth, not this
list. Before committing:

```bash
.venv/bin/ruff check --fix .
.venv/bin/black .
```

The pre-commit hook in `tools/hooks/` blocks commits that fail either. Run
ruff first and Black second — Black owns the final layout.

Line length, quote style, naming and import order are all enforced, so they are
not restated here — `ruff check` and `black --check` are the authority. Black is
pinned to 26.5.1 in `pyproject.toml`; an unpinned Black formats differently
across versions.

Not enforced, so worth stating:

- Type hints on function signatures. `ruff --select ANN` reports 146 gaps today,
  so this is not a gate — annotate new code, do not retrofit opportunistically.
- Private members prefixed with underscore.
- Comments explain why, not what. The code already shows what it does.

### Design rules no linter can check

Each of these was earned from a real defect in this repo. They are specific on
purpose: a general appeal to the Zen of Python does not tell you what to do at
the branch point.

- **A failed dependency must not degrade into a plausible wrong answer.**
  `WordList` used to log a load failure and continue with `_dict = None`, after
  which `is_valid_word` returned False for every word — indistinguishable to the
  player from "not a word". It now raises `DictionaryUnavailableError`, so a
  broken install fails at startup instead of playing badly. Do not reintroduce
  this shape: a dependency that is required should raise, not return a default
  that looks like a real answer. Genuine fallbacks (a missing DAWG dropping to
  brute force, a missing patched dictionary dropping to upstream) stay silent
  because they still produce correct results.
- **Event and message handling dispatches to named handlers.** `server/app.py`
  `_dispatch` (16 arms, 2 levels) and `main.py` `_handle_event` are both the
  pattern: a short precedence ladder that routes to one named method per case.
  `run()` used to be the counter-example at 152 lines and 10 levels; it is now
  6 lines over 14 handlers, none deeper than 3. Keep new cases as new handlers
  rather than new branches inside an existing one.
- **Catch the specific exception, and check what it actually means.**
  `except WebSocketDisconnect: pass` in `server/app.py` is correct — a
  disconnect is normal control flow, explicitly named, with cleanup in
  `finally`. `tools/build_dawg.py` used `except OSError: pass`, which could not
  distinguish an absent blocklist (fine) from an unreadable one (a real
  problem); it now tests for absence first and warns on the rest.
  The loop in `websocket_endpoint` read every exception as "not JSON". When
  `send` began to hide the error of a closed connection, the loop lost its only
  exit and stopped the server for all players. So before a function hides an
  error, look for callers that need it as a signal.

## Writing Style

Prose in this repository follows `docs/STYLE.md`. That covers documentation,
commit messages and issue text. Code and code comments are not covered by it.

Vale enforces the mechanical parts from `styles/Klaus/`, and the pre-commit hook
runs it on staged Markdown. Banned phrases are errors and block the commit;
sentence length and em dash counts are warnings, because they have legitimate
exceptions. Suppress one rule with `<!-- vale Klaus.Banned = NO -->` and restore
it with `= YES`. To check every tracked file rather than the staged ones, run
`vale $(git ls-files '*.md')`, since a bare `vale .` walks ignored directories.
The setup is documented in `docs/STYLE.md`.

Two rules that Vale cannot check and that matter most here. Write for a fluent
non-native English speaker, which means avoiding phrasal verbs, idioms and long
noun stacks rather than simplifying the vocabulary. And prefer the version that
reads faster even when it is longer, because dense shorthand costs the reader
more time than plain sentences.

## Git Conventions

- Conventional Commits: `<type>(<scope>): <description>` (feat, fix, docs, style, refactor, test, chore, perf)
- Subject line ≤72 chars, imperative mood, no trailing period
- Wrap the body at 72 characters, separated from the subject by a blank line
- Branches: `feature/<name>`, `fix/<description>`, `release/v<version>`
