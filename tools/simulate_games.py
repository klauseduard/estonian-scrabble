"""Let computers play each other and measure what the rules of the case game do.

    SCRABBLE_LEXICON=generated uv run --python 3.12 python -m tools.simulate_games \\
        --games 200 [--rules case|classic] [--players strong weak]

Each game has its own seed, so a run can be repeated. The players:

- strong: the computer opponent of the game, which sees every move;
- easy:   the mild computer opponent;
- weak:   sees a random 3% of the legal moves and takes the best of them. A
          player who sees everything says little about people.

Prints a table and, with --out, writes the numbers as JSON.
"""

import argparse
import collections
import json
import multiprocessing
import os
import random
import time
from typing import Dict, List, Optional, Tuple

from game.ai_player import Move, _calculate_move_score, find_all_moves, select_move
from game.case_card import CASE_GROUPS, FOREIGN_LETTERS, offers_for
from game.forms import CASES, FormIndex
from game.state import GameState
from wordlist import make_wordlist

WEAK_SHARE = 0.03
PLAYERS = ("strong", "easy", "weak")

_wordlist = None
_cases: Optional[FormIndex] = None


def _load(rules: str) -> None:
    global _wordlist, _cases
    _wordlist = make_wordlist()
    _cases = FormIndex.load() if rules == "case" else None


def _claim_points(game: GameState):
    """What the best claim for the words of a move is worth to the current player."""
    if game.case_index is None:
        return None
    card = game.current_player.card

    def points(words) -> int:
        return max((offer.total for offer in offers_for(words, card, game.case_index)), default=0)

    return points


def _choose(game: GameState, player: str, points) -> Optional[Move]:
    board, rack = game.board, game.current_player.rack
    if player != "weak":
        return select_move(
            board,
            rack,
            game.wordlist.strict,
            game.first_move,
            player,
            supply=game.supply,
            case_points=points,
        )
    moves = find_all_moves(board, rack, game.wordlist.strict, game.first_move, supply=game.supply)
    if not moves:
        return None
    seen = random.sample(moves, max(1, int(len(moves) * WEAK_SHARE)))
    for move in seen:
        _calculate_move_score(board, move)
        move.raw_score += points(move.words_formed) if points else 0
    return max(seen, key=lambda move: move.raw_score)


def play(job: Tuple[int, List[str]]) -> List[Dict]:
    """Play one game. Returns what each player did."""
    seed, players = job
    random.seed(seed)
    game = GameState(num_players=len(players), wordlist=_wordlist, case_index=_cases)
    stats = [collections.Counter() for _ in players]
    claims: List[List[str]] = [[] for _ in players]
    while not game.game_over:
        i = game.current_player_idx
        stat, points = stats[i], _claim_points(game)
        state = random.getstate()
        move = _choose(game, players[i], points)
        stat["turns"] += 1
        if move is None:
            game.next_player()
            continue
        if points is not None:
            # The same choice, with the same luck, by a player without a card
            random.setstate(state)
            plain = _choose(game, players[i], None)
            stat["other_move"] += plain.tiles != move.tiles
            stat["free_claim"] += points(plain.words_formed) > 0
        before = game.current_player.score
        game.lay_move(move)
        game.validate_current_placement()
        offers = game.case_offers()
        stat["supply"] += move.supply_square is not None
        assert game.commit_turn(claim=offers[0].case if offers else None)
        if offers:
            claims[i].append(offers[0].case)
            stat["card_points"] += offers[0].total
            stat["groups"] += offers[0].group is not None
        # A last move also changes the score by the tiles that are left
        stat["last"] += game.game_over
        stat["points"] += game.players[i].score - before if not game.game_over else 0
    for i, player in enumerate(game.players):
        stats[i]["foreign_left"] = sum(tile in FOREIGN_LETTERS for tile in player.rack)
        stats[i]["score"] = player.score
    best = max(player.score for player in game.players)
    return [
        {**stat, "player": name, "claims": its, "won": player.score == best, "seed": seed}
        for stat, name, its, player in zip(stats, players, claims, game.players)
    ]


def _mean(rows: List[Dict], key: str) -> float:
    return sum(row.get(key, 0) for row in rows) / len(rows)


def report(results: List[List[Dict]], case_rules: bool) -> List[str]:
    """A line for each measurement, with a column for each kind of player."""
    rows = [row for game in results for row in game]
    kinds = sorted({row["player"] for row in rows}, key=PLAYERS.index)
    of = {kind: [row for row in rows if row["player"] == kind] for kind in kinds}
    lines = [f"{'':46}" + "".join(f"{kind:>9}" for kind in kinds)]

    def line(label: str, value, form: str = "{:.1f}") -> None:
        lines.append(f"{label:46}" + "".join(f"{form.format(value(of[k])):>9}" for k in kinds))

    line("score at the end", lambda r: _mean(r, "score"))
    line("turns", lambda r: _mean(r, "turns"))
    line("games won", lambda r: _mean(r, "won"), "{:.0%}")
    line("foreign tiles left in the rack", lambda r: _mean(r, "foreign_left"), "{:.2f}")
    if not case_rules:
        return lines
    line("supply tiles used", lambda r: _mean(r, "supply"), "{:.2f}")
    line("cases claimed", lambda r: sum(len(x["claims"]) for x in r) / len(r))
    line("groups completed", lambda r: _mean(r, "groups"), "{:.2f}")
    line("points of the card in a game", lambda r: _mean(r, "card_points"))
    line(
        "share of the points from the card",
        lambda r: _mean(r, "card_points") / max(1, _mean(r, "points")),
        "{:.0%}",
    )
    line(
        "turns where the card led to another move",
        lambda r: _mean(r, "other_move") / _mean(r, "turns"),
        "{:.0%}",
    )
    line(
        "turns where a move without the card had one too",
        lambda r: _mean(r, "free_claim") / _mean(r, "turns"),
        "{:.0%}",
    )
    lines.append("claimed in a game, share of the players:")
    for case in CASES:
        line(f"  {case}", lambda r, c=case: sum(c in x["claims"] for x in r) / len(r), "{:.0%}")
    lines.append("groups: " + ", ".join(f"{g.key} {g.needed}/{len(g.cases)}" for g in CASE_GROUPS))
    return lines


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--games", type=int, default=100)
    parser.add_argument("--rules", choices=("case", "classic"), default="case")
    parser.add_argument("--players", nargs="+", choices=PLAYERS, default=["strong", "strong"])
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--out", help="write the numbers of every game to this file")
    args = parser.parse_args(argv)
    t0 = time.monotonic()
    jobs = [(args.seed + i, args.players) for i in range(args.games)]
    with multiprocessing.Pool(os.cpu_count(), _load, (args.rules,)) as pool:
        results = pool.map(play, jobs, chunksize=1)
    print(f"{args.games} games, rules: {args.rules}, {time.monotonic() - t0:.0f} s")
    print("\n".join(report(results, args.rules == "case")))
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(results, f)


if __name__ == "__main__":
    main()
