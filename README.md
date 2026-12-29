# Eesti sõnamäng

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)](https://www.python.org/downloads/)
[![Estonian](https://img.shields.io/badge/language-Estonian-green.svg)](https://en.wikipedia.org/wiki/Estonian_language)

An Estonian word game for the browser: alone against the computer, or with up to four players on their own devices. The players lay letter tiles on a board, and the words cross as in a crossword. The players need no account and no installation. One person runs the server and sends the others a link.

The game knows the inflected forms of Estonian words, and it has the letters õ, ä, ö, ü, š and ž with the official Estonian distribution.

> [🇪🇪 Eestikeelne README](README.et.md)

![The game with four players: the board, the scores, the moves and the messages](screenshots/web_game.webp)

| First page | Waiting room | On a phone |
|---|---|---|
| ![First page by day: a board, and a rack that says MÄNGIME](screenshots/web_first_page.webp) | ![Waiting room in the evening, with the code of the room and four players](screenshots/web_waiting_room.webp) | ![The same game on a phone](screenshots/web_phone.webp) |

## What it does

- **Players:** two to four, people and computers in any mix. The computer plays an easy or a strong game.
- **Vormimäng**, a second kind of game: two cards beside the board list the 14 cases and 14 forms of the verb. Who lays a word in one of these forms can claim it for 5, 10 or 15 extra points, before anybody else does. F, Š, Z and Ž are not in the bag but lie beside the board for everybody.
- **Doomino**, a third kind of game: some tiles hold two letters that often stand together, such as KA and ST. A pair goes only into words across or only into words down. A rack holds four pairs and five single letters.
- **Invitation:** a link or a code of four letters opens the room. Whoever opens the link enters only a name.
- **Hints:** a player who is stuck can ask for a word. The others see that a hint was used, and the host can switch hints off.
- **Refused words:** the game says why it refuses a move. Players can approve a word that the list lacks.
- **Challenge:** a move can be challenged. Who plays alone against computers can challenge their moves too.
- **Time:** optionally a limit for each turn, or a chess clock for the whole game.
- **Messages and moves** stand in one list in the order of time. A tap on a played word shows which word it is a form of, with a link to the dictionary [Sõnaveeb](https://sonaveeb.ee).
- **The move of another player** begins with a knock on the table and is laid tile by tile. All sounds can be switched off.
- **Settings:** two boards, six surfaces of the table, two looks of the list, and a 3D view for large windows.
- **Best results:** at the end of a game the players can see the five best results for each kind of game and each number of players. A result gets there only when the player asks for it, because everybody can see the name. Results of computers do not count, and neither does a game in which the player asked for a hint.
- **Return:** a reload brings the player back by itself. Later the first page offers the open game with one button. A game that everybody left is kept for six hours. When a new version of the server starts, the games go on after a few seconds.

The interface of the game is in Estonian.

## Run it

You need [uv](https://docs.astral.sh/uv/) and Python 3.12.

```bash
git clone https://github.com/klauseduard/estonian-scrabble.git
cd estonian-scrabble
uv sync --group server
uv run uvicorn server.app:app
```

Then open http://localhost:8000. The first start downloads the Hunspell dictionary and builds the word graph, which takes about 40 seconds. Later starts take a few seconds.

Vormimäng needs the file `dict/forms.marshal`, which is not in this repository. Without it the first page does not offer Vormimäng. [docs/lexicon.md](docs/lexicon.md) tells how to build the file.

To play with others in the same network, start the server with `--host 0.0.0.0`. Then open the game yourself at the network address of your computer and not at `localhost`, because the invitation link repeats the address in your browser. For players elsewhere the server needs a public address with HTTPS, for example behind a reverse proxy.

### Docker

The image uses the generated word list, which is not in this repository. `docker build` therefore stops at a fresh clone. First build `generated_forms.txt`, `generated_no_clitic.txt`, `attested_forms.txt` and `forms.marshal` in `dict/`; [docs/lexicon.md](docs/lexicon.md) lists the steps. Then:

```bash
docker compose up --build
```

The game is at http://localhost:8080, for this computer only. Put a web server with HTTPS in front of it for players elsewhere.

`docker-compose.yml` limits what the container can do and use: 1 GB of memory, a user without rights, and 100 MB of logs. With `SCRABBLE_LOG_DRIVER=journald` the messages go to the journal of a Linux system instead, where they outlive the container. The container keeps its data in a volume. If you set `SCRABBLE_DATA` to a folder of your own, give this folder to the user of the container first: `chown 10001 <folder>`.

### Settings of the server

| Variable | Meaning |
|---|---|
| `SCRABBLE_LEXICON` | `hunspell` (default) or `generated` |
| `SCRABBLE_PUBLIC_URL` | the public address of the game, such as `https://example.org/scrabble/`; networks need it to show the picture of a shared link |
| `SCRABBLE_ADMIN_PASSWORD` | turns on the page `/admin`, which shows who plays and since when |
| `SCRABBLE_WORD_LOG` | a file that collects the words that the game refused, without names; in Docker for example `/data/words.tsv` |
| `SCRABBLE_GAMES` | a file in which the games wait while the server stops and starts again; the next start deletes it. `docker-compose.yml` sets it. Without it, a restart ends the games |
| `SCRABBLE_RESULTS` | the file that holds the best results. `docker-compose.yml` sets it. Without it, nobody is asked for a result, and there are no tables |

## How to play

1. Enter your name. Choose a computer as your opponent, or create a game and send the link to the others.
2. Choose a tile on your rack and then a square on the board. On a computer you can also drag it.
3. Choose a tile on the board to take it back, as long as the move is not confirmed.
4. Confirm the move with **Kinnita käik**.
5. The button **Abi** opens the rules, and **Sätted** beside it opens the settings.

The full rules of all three kinds of games are in [docs/game_rules.md](docs/game_rules.md).

The rules are those of ordinary Scrabble with the Estonian letters. All seven tiles in one move give 50 extra points.

### Can a person beat the strong computer?

Yes. In the picture a person has won with 385 to 343 points. The word LUGEJAT, with all seven tiles in one move, brought 100 of them. The computer considers every move that it finds for its letters. But it does not know the letters of the others, and it does not think about their next move.

![A finished game: the board holds the word LUGEJAT, and a person has beaten the strong computer 385 to 343](screenshots/web_win.webp)

## The word list

There are two, and both accept inflected forms:

- **`hunspell`** is the Estonian dictionary of LibreOffice, patched for this game. It is downloaded at the first start.
- **`generated`** holds 3.2 million forms from the lexicon of [Vabamorf](https://github.com/Filosoft/vabamorf), with compounds that the Estonian Wikipedia uses. It is stricter and better, and it needs a build of its own.

With the generated list, people and computers play with the same words. With Hunspell the computer leaves out compounds, because that dictionary also builds some that nobody uses. [docs/algorithms.md](docs/algorithms.md) explains how millions of forms fit into 1 MB, and how the computer finds every legal move.

## The desktop version

The project began in 2025 as a Pygame program for two to four players at one computer. It still works, in Estonian and in English:

```bash
uv sync
uv run python main.py
```

![The desktop version with a valid word](screenshots/valid_word.png)

## The code

| Folder | Contents |
|---|---|
| `game/` | the rules, the check of words, the search for moves |
| `server/` | the FastAPI server: rooms, WebSocket messages, the admin page |
| `web/` | the page in plain JavaScript and CSS, without a build step |
| `wordlist.py`, `tools/`, `data/` | the word lists and how they are made |
| `main.py`, `ui/` | the desktop version |
| `tests/` | unit tests |
| `docs/` | the algorithms, the design of the page, the writing style |

Run the tests with:

```bash
uv run python -m unittest discover tests
```

`ruff` and `black` keep the code in shape, and `tools/hooks/install.sh` installs the check before each commit. [CLAUDE.md](CLAUDE.md) holds the commands and the design rules of the project.

Report bugs and ideas in [GitHub Issues](https://github.com/klauseduard/estonian-scrabble/issues), or write to klaus.eduard@gmail.com.

## Origin and licence

This is a hobby project and an experiment in programming with AI. The desktop version was made with Cursor in 2025, and the web version with Claude Code in 2026.

The code is available under the MIT License. Scrabble is a trademark, and this game has no connection with its owners.

The sounds in `web/snd/` are in the public domain (CC0). The tiles, the knock and the bag come from the packs [Casino Audio](https://kenney.nl/assets/casino-audio), [Impact Sounds](https://kenney.nl/assets/impact-sounds) and [RPG Audio](https://kenney.nl/assets/rpg-audio) by Kenney. The keys come from [Keyboard Soundpack 1](https://opengameart.org/content/keyboard-soundpack-1-typing-and-single-keystrokes) by unicaegames.
