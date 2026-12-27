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

# Copy game logic, server, web frontend, and wordlist
COPY game/ game/
COPY server/ server/
COPY web/ web/
COPY tools/ tools/
COPY data/ data/
COPY wordlist.py .

ENV PATH="/app/.venv/bin:$PATH"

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
CMD exec uvicorn server.app:app --host 0.0.0.0 --port ${PORT:-8080} --ws-max-size 4096 \
    --no-access-log --log-level warning
