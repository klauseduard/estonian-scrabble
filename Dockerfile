FROM python:3.12-slim

# uv, pinned to the version that produced uv.lock.
COPY --from=ghcr.io/astral-sh/uv:0.11.6 /uv /bin/uv

WORKDIR /app

ENV UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1

# Dependencies first, so this layer is rebuilt only when the lock file changes.
# --no-dev drops black and ruff; naming only the server group drops pygame,
# which the server has never imported and the old image installed anyway.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --group server

ENV PATH="/app/.venv/bin:$PATH"

# The word lists take most of the time of a build. They stand before the
# code of the game, so that a change of the server or the page takes them from
# the build before. Each file here is copied once: the server compares its date
# with the word lists, and a newer copy further down would make them look old.
COPY tools/__init__.py tools/patch_dictionary.py tools/build_dawg.py tools/word_forms.py tools/
COPY data/ data/
COPY game/constants.py game/dawg.py game/
COPY wordlist.py .

# Pre-download and patch the Estonian Hunspell dictionary, so that
# SCRABBLE_LEXICON=hunspell at `docker run` still starts without a download.
RUN python -c "from wordlist import WordList; WordList()"

# The generated word list serves humans and the AI. Its sources need EstNLTK
# and the Wikipedia dump, so they are built outside the image and copied into
# dict/ before `docker build` (see docs/lexicon.md); a missing file fails the build
# here instead of the server failing at the first game.
COPY dict/generated_forms.txt dict/generated_no_clitic.txt dict/attested_forms.txt \
     dict/forms.marshal dict/
RUN python -m tools.build_dawg --source generated
ENV SCRABBLE_LEXICON=generated

COPY game/ game/
COPY server/ server/
COPY web/ web/

# Stop here if a word list is missing or older than its sources. The server
# would build it again at the start, and it has no right to write there.
RUN python -c "from tools.build_dawg import dawg_stale as old; \
from tools.patch_dictionary import patched_dictionary_stale as patch_old; \
assert not (patch_old() or old() or old(source='generated')), 'a word list is old'"

# The game runs as a user without rights. The code stays with root, so that the
# game cannot change it; only /data, the place of the word log, is its own. The
# number is fixed, because a folder of the host has to belong to the same one.
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin scrabble \
    && mkdir /data && chown scrabble /data
USER scrabble

EXPOSE 8080

# The port is open only to the web server in front (docker-compose.yml), so what
# that server tells about the address of a visitor can be believed. Without this
# the limits of server/limits.py for one address would not apply.
ENV FORWARDED_ALLOW_IPS=*

# Use $PORT env var if set (Heroku), otherwise default to 8080. The longest
# message of a page is a chat text of 200 characters. The limit is that low
# because a message takes more memory than it has bytes on the way. The
# web server in front keeps a log of the requests, and the addresses of the
# players need not stand in a second one. The log level removes the lines about
# WebSockets, which --no-access-log leaves in.
#
# The web server in front keeps an unused connection for two minutes (the
# default of Caddy), and uvicorn would close it after 5 seconds. The page asks
# every 5 seconds whether an open game waits. The question then sometimes met a
# connection that was just being closed, and the player got the error 502. So
# uvicorn must wait longer than the web server.
CMD exec uvicorn server.app:app --host 0.0.0.0 --port ${PORT:-8080} --ws-max-size 4096 \
    --timeout-keep-alive 150 --no-access-log --log-level warning
