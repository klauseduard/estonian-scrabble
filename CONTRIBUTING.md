# Contributing to Estonian Scrabble

Bugs and ideas are welcome in [GitHub Issues](https://github.com/klauseduard/estonian-scrabble/issues), in Estonian or English. For a larger change, open an issue first.

## Prepare

You need [uv](https://docs.astral.sh/uv/) and Python 3.12. The tests of the page need Node.js 22; without it they are skipped.

```bash
git clone https://github.com/klauseduard/estonian-scrabble.git
cd estonian-scrabble
uv sync
tools/hooks/install.sh
```

`uv sync` creates `.venv` with the exact versions in `uv.lock`, including the linters. `install.sh` adds a check before each commit.

The check also looks at prose in Markdown, if you have [Vale](https://vale.sh). Vale is optional. It is a single program without dependencies:

```bash
curl -sfL https://github.com/errata-ai/vale/releases/download/v3.18.0/vale_3.18.0_Linux_64-bit.tar.gz \
  | tar xz -C ~/.local/bin vale
```

Dependencies are declared in `pyproject.toml` and pinned in `uv.lock`. There are no `requirements*.txt` files. If a tool needs one, generate it:

```bash
uv export --no-dev --group server --format requirements-txt > requirements.txt
```

## Work

[CLAUDE.md](CLAUDE.md) holds the commands and the design rules of the project, for people as well as for coding agents. The rules for the server, the page and the word lists are in `.claude/rules/`. If you want to add a word, see [docs/lexicon.md](docs/lexicon.md).

- Write a test that fails before your change.
- Run all tests. The check before a commit does not run them.
- No test runs the page in a browser. If you change `web/`, try it in a wide window and in a phone size.

## Send a change

Make a branch such as `fix/<name>` or `feature/<name>`, and open a pull request. Tell in it what was wrong or missing, what you changed and how you checked it. Add a picture if the page looks different.

The form of a commit message is in [CLAUDE.md](CLAUDE.md), under "Text and commits".
