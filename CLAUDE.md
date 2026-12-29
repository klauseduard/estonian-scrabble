# CLAUDE.md

Eesti sõnamäng, which was called Estonian Scrabble until December 2026. Scrabble is a trademark of somebody else: the pages of the game do not use the word, and the names inside the code stay. The web game is the main version: a FastAPI server in `server/`, the rules in `game/`, and a page in `web/` without a build step. `main.py` and `ui/` are the older desktop game, which uses the same rules.

This file holds only what the code does not tell. Do not describe the structure of the code here, because such text gets out of date. What concerns one part stands in `.claude/rules/` and loads when you touch that part.

## Commands

```bash
uv sync                                       # all packages, from uv.lock
uv run uvicorn server.app:app                 # the web game, http://localhost:8000
uv run python main.py                         # the desktop game
uv run python -m unittest discover tests      # all tests, about a minute
uv run python -m unittest tests.test_server   # one file
uv run ruff check --fix .                     # first ruff,
uv run black .                                # then Black, which owns the layout
vale $(git ls-files '*.md')                   # prose; `vale .` would walk ignored directories
tools/hooks/install.sh                        # the check before each commit
```

The check before a commit looks at ruff, Black, Vale and the width of diagrams. It runs no tests, so run all of them yourself.

A fresh clone plays with the Hunspell dictionary and without Vormimäng. The public game uses a larger list that git does not hold; `docs/lexicon.md` tells how to build it.

## What surprises

- The repository is public. A security hole that is not repaired, the address of a server or a password must not stand in a file, a commit message, an issue or a pull request. Working material goes into `sketches/`, which git ignores, and so do design documents and plans, also those of the skills of Superpowers.
- A planned restart carries the games over to the next server (`server/saved_games.py`). It drops them if `Room` or `GameState` has a new, renamed or missing attribute. Before such a deployment, wait until `/stats` shows `players_connected` 0. If a value keeps its name and gets another meaning, raise `FORMAT` there.
- `tests/classic_game.json` holds recorded games of classic Scrabble. If its test fails after a change for another kind of game, the change is wrong and not the file.
- `docs/shortcomings.md` lists what the game does badly on purpose, with the reason. Add a decision of this kind there.

## Design rules

Each rule comes from a real defect in this repository.

- **Changing state lives in few deep modules; everything else is a function with clear input and output.** A deep module does much behind a small interface, so its callers need to know little. Ask first which of the two a piece of code is.
  - *Something lives long and changes*, such as the board, the open move or a timer. Its parts affect each other, so it needs one owner. `Room.open_move` replaced six fields that every handler had to clear in the right order.
  - *Data flows through once*, such as the build of the word list, the search for a move or the text about a move. A file or a value goes in and another comes out, and a test needs no server and no browser. Keep the reading of state and the sending of messages out of it.
- **A failed dependency must not turn into a plausible wrong answer.** `WordList` once logged that the dictionary was missing and went on. Every word was then "not a word", and no player could tell why. A required dependency raises an error. A fallback may stay silent only if its results are still correct.
- **One named handler for each message or event.** `_dispatch` in `server/app.py` shows the shape. A new case is a new handler and not a new branch inside an old one.
- **Catch the specific exception, and check what it means.** The loop that reads the messages of a player took every exception for "not JSON". When `send` began to hide the error of a closed connection, the loop lost its only exit and stopped the server for everybody. Before a function hides an error, look for callers that need it as a signal.

Comments explain why. The code already shows what it does.

## Text and commits

Documentation, commit messages and issues follow `docs/STYLE.md`. Before each commit, Vale checks the mechanical part in the Markdown files of the commit, but not the commit message. Two rules need a person: write for a fluent reader who is not a native speaker, without phrasal verbs, idioms and long noun stacks; and prefer the version that reads faster, even when it is longer.

- Conventional Commits, `<type>(<scope>): <description>`, with one of feat, fix, docs, style, refactor, test, chore, perf.
- The subject has at most 72 characters, imperative mood and no period. Wrap the body at 72.
- Branches are `feature/<name>`, `fix/<name>` or `docs/<name>`.
