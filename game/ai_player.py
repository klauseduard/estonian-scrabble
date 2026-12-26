"""AI player for Estonian Scrabble.

Move generation (issue #40): when the wordlist exposes a DAWG
(``wordlist.dawg``), moves are generated Appel & Jacobson style — the
dictionary traversal IS the search, finding every legal move in
milliseconds, including bingos and blank plays. Without a DAWG (mock
wordlists in tests, or a failed DAWG build) the legacy brute-force
generate-and-test search runs with a time budget.

Two modes, which with the DAWG are purely selection policy:
  - easy:   deliberately mild — picks a mid-range move, never the best.
  - strong: heuristic best move (score + rack balance + position).

Legacy difficulty names map onto these: easy = easy; medium, hard and
fast = strong.

The module is pure game-logic — no UI or server dependencies — so it
works with both the Pygame desktop client and the FastAPI web server.
"""

import itertools
import random
import time
from dataclasses import dataclass, field
from typing import AbstractSet, Callable, Dict, List, Optional, Sequence, Set, Tuple

from .constants import (
    DOUBLE_LETTER_SCORE,
    DOUBLE_WORD_SCORE,
    LETTER_DISTRIBUTION,
    RACK_SIZE,
    TRIPLE_LETTER_SCORE,
    TRIPLE_WORD_SCORE,
    VOWELS,
)
from .dawg import Dawg
from .domino import BONUS_LETTERS, Pair, letters_of, sort_of

# Wall-clock budgets per move (seconds)
FAST_TIME_BUDGET = 1.5
STRONG_TIME_BUDGET = 12.0

# Blank substitutions are tried in this order (common letters first)
# so the time budget is spent on the most promising designations.
BLANK_LETTERS = "aeistulkomnrdgvhjpbõäöüfšzž"


@dataclass
class Move:
    """A candidate move the AI might play."""

    tiles: List[Tuple[int, int, str]]  # (row, col, letter) placements
    words_formed: List[str]
    blanks: Set[Tuple[int, int]] = field(default_factory=set)  # blank-tile positions
    raw_score: int = 0
    heuristic_score: float = 0.0
    supply_square: Optional[Tuple[int, int]] = None  # the tile that is not from the rack
    pairs: Tuple[Pair, ...] = ()  # in Doomino: the tiles that hold two letters

    @property
    def positions(self) -> Set[Tuple[int, int]]:
        return {(r, c) for r, c, _ in self.tiles}

    @property
    def rack_tiles(self) -> List[str]:
        """The tiles that leave the rack."""
        of_pairs = {square for pair in self.pairs for square in pair.squares}
        singles = [
            "_" if (r, c) in self.blanks else letter
            for r, c, letter in self.tiles
            if (r, c) != self.supply_square and (r, c) not in of_pairs
        ]
        return singles + [pair.tile for pair in self.pairs]


# ---------------------------------------------------------------------------
# Board helpers
# ---------------------------------------------------------------------------


def _get_anchors(board: List[List[Optional[str]]], first_move: bool) -> Set[Tuple[int, int]]:
    """Return empty cells adjacent to existing tiles (or center on first move)."""
    size = len(board)
    if first_move:
        center = size // 2
        return {(center, center)}

    anchors: Set[Tuple[int, int]] = set()
    for r in range(size):
        for c in range(size):
            if board[r][c] is not None:
                continue
            for dr, dc in [(0, 1), (1, 0), (0, -1), (-1, 0)]:
                nr, nc = r + dr, c + dc
                if 0 <= nr < size and 0 <= nc < size and board[nr][nc] is not None:
                    anchors.add((r, c))
                    break
    return anchors


def _read_word(board, row, col, dr, dc):
    """Read the contiguous word through (row, col) in direction (dr, dc).

    Returns (word_str, [(r,c), ...]) or None if single letter.
    """
    size = len(board)
    # Find start of the word
    sr, sc = row, col
    while sr - dr >= 0 and sc - dc >= 0 and sr - dr < size and sc - dc < size:
        if board[sr - dr][sc - dc] is None:
            break
        sr -= dr
        sc -= dc

    word = ""
    positions = []
    cr, cc = sr, sc
    while 0 <= cr < size and 0 <= cc < size and board[cr][cc] is not None:
        word += board[cr][cc]
        positions.append((cr, cc))
        cr += dr
        cc += dc

    if len(word) > 1:
        return word, positions
    return None


def _cross_word(board, row, col, direction):
    """Get the cross-word formed at (row, col) perpendicular to *direction*.

    direction: (dr, dc) of the main word.
    Returns the cross-word string or None if no cross-word.
    """
    # Perpendicular direction
    if direction == (0, 1):  # horizontal main → check vertical cross
        cdr, cdc = 1, 0
    else:  # vertical main → check horizontal cross
        cdr, cdc = 0, 1

    return _read_word(board, row, col, cdr, cdc)


# ---------------------------------------------------------------------------
# Move generation
# ---------------------------------------------------------------------------


def _generate_line_moves(
    board: List[List[Optional[str]]],
    rack: List[str],
    anchor_row: int,
    anchor_col: int,
    dr: int,
    dc: int,
    wordlist,
    validation_cache: Dict[str, bool],
    first_move: bool,
    lengths: range,
    full_perm_max_length: int,
    deadline: Optional[float] = None,
    blank_indices: Optional[Set[int]] = None,
) -> List[Move]:
    """Generate valid moves through *anchor* in direction (dr, dc).

    *lengths* selects how many rack tiles to try placing. Combinations up
    to *full_perm_max_length* tiles get every permutation; longer ones
    get a single permutation (full enumeration of 6!–7! orderings would
    blow any budget). *deadline* (time.monotonic) aborts the search.
    *blank_indices* marks rack positions that are really blank tiles
    substituted with a letter — their placements score 0.
    """
    size = len(board)
    moves: List[Move] = []
    blank_indices = blank_indices or set()

    # Determine how far we can extend before and after the anchor
    # "Before" = opposite of (dr, dc)
    max_before = 0
    r, c = anchor_row - dr, anchor_col - dc
    while 0 <= r < size and 0 <= c < size and board[r][c] is None:
        max_before += 1
        r -= dr
        c -= dc
    # Cap at rack size
    max_before = min(max_before, len(rack))

    # Try different starting offsets (how many cells before the anchor)
    for before in range(max_before + 1):
        start_r = anchor_row - before * dr
        start_c = anchor_col - before * dc

        usable = list(range(len(rack)))
        for length in lengths:
            if length > len(rack) or length > 7:
                continue
            for combo in itertools.combinations(usable, length):
                if deadline is not None and time.monotonic() > deadline:
                    return moves
                if length > full_perm_max_length:
                    perms = [combo]  # one ordering only for long placements
                else:
                    perms = itertools.permutations(combo)
                for perm in perms:
                    if deadline is not None and time.monotonic() > deadline:
                        return moves
                    tiles_placed = []
                    blank_positions: Set[Tuple[int, int]] = set()
                    temp_board = [row[:] for row in board]
                    pr, pc = start_r, start_c
                    tile_idx = 0

                    # Walk along the line, placing tiles in empty cells
                    tiles_used = 0
                    while tiles_used < len(perm) and 0 <= pr < size and 0 <= pc < size:
                        if temp_board[pr][pc] is None:
                            rack_idx = perm[tile_idx]
                            letter = rack[rack_idx]
                            temp_board[pr][pc] = letter
                            tiles_placed.append((pr, pc, letter))
                            if rack_idx in blank_indices:
                                blank_positions.add((pr, pc))
                            tile_idx += 1
                            tiles_used += 1
                        # else: existing tile, skip over it
                        pr += dr
                        pc += dc

                    if not tiles_placed:
                        continue

                    # Must include the anchor
                    placed_positions = {(r, c) for r, c, _ in tiles_placed}
                    if (anchor_row, anchor_col) not in placed_positions:
                        # Check if anchor is covered by an existing tile in the line
                        if board[anchor_row][anchor_col] is not None:
                            pass  # anchor is an existing tile we're extending from
                        else:
                            continue

                    # First move must cover center
                    if first_move:
                        center = size // 2
                        main_word_info = _read_word(
                            temp_board, tiles_placed[0][0], tiles_placed[0][1], dr, dc
                        )
                        if main_word_info:
                            word_positions = main_word_info[1]
                            if (center, center) not in [(r, c) for r, c in word_positions]:
                                continue

                    # Check the main word formed
                    main_word_info = _read_word(
                        temp_board, tiles_placed[0][0], tiles_placed[0][1], dr, dc
                    )
                    if main_word_info is None:
                        continue

                    main_word, main_positions = main_word_info
                    words_formed = []

                    # Validate main word
                    if main_word not in validation_cache:
                        validation_cache[main_word] = wordlist.is_valid_word(main_word)
                    if not validation_cache[main_word]:
                        continue
                    words_formed.append(main_word)

                    # Validate all cross-words
                    cross_valid = True
                    for tr, tc, _ in tiles_placed:
                        cw = _cross_word(temp_board, tr, tc, (dr, dc))
                        if cw is not None:
                            cw_str = cw[0]
                            if cw_str not in validation_cache:
                                validation_cache[cw_str] = wordlist.is_valid_word(cw_str)
                            if not validation_cache[cw_str]:
                                cross_valid = False
                                break
                            words_formed.append(cw_str)

                    if not cross_valid:
                        continue

                    # Valid move found!
                    moves.append(
                        Move(
                            tiles=tiles_placed,
                            words_formed=words_formed,
                            blanks=blank_positions,
                        )
                    )

    return moves


# ---------------------------------------------------------------------------
# DAWG-based move generation (Appel & Jacobson 1988) — issue #40
# ---------------------------------------------------------------------------


def _dawg_cross_context(board, r: int, c: int) -> Tuple[str, str]:
    """Contiguous letters above and below (r, c) in *board*'s columns."""
    size = len(board)
    up = []
    i = r - 1
    while i >= 0 and board[i][c] is not None:
        up.append(board[i][c])
        i -= 1
    up.reverse()
    down = []
    i = r + 1
    while i < size and board[i][c] is not None:
        down.append(board[i][c])
        i += 1
    return "".join(up), "".join(down)


def _dawg_cross_checks_for_row(board, r: int, dawg: Dawg) -> List[Optional[Set[str]]]:
    """For each empty square in row r: letters allowed by the vertical word.

    None means unconstrained (no vertical neighbors). An empty set means
    the square cannot legally take any tile.
    """
    size = len(board)
    checks: List[Optional[Set[str]]] = [None] * size
    for c in range(size):
        if board[r][c] is not None:
            continue
        up, down = _dawg_cross_context(board, r, c)
        if not up and not down:
            continue
        allowed = set()
        node = 0
        ok = True
        for ch in up:
            node = dawg.edges[node].get(ch)
            if node is None:
                ok = False
                break
        if ok:
            for ch, nxt in dawg.edges[node].items():
                cur = nxt
                good = True
                for dch in down:
                    cur = dawg.edges[cur].get(dch)
                    if cur is None:
                        good = False
                        break
                if good and dawg.finals[cur]:
                    allowed.add(ch)
        checks[c] = allowed
    return checks


def _dawg_scan_rows(board, rack_counts, dawg, anchors, moves, transposed: bool):
    """Generate all moves whose main word is horizontal in *board*."""
    size = len(board)
    edges = dawg.edges
    finals = dawg.finals

    for r in range(size):
        row = board[r]
        row_anchor_cols = [c for c in range(size) if (r, c) in anchors]
        if not row_anchor_cols:
            continue
        checks = _dawg_cross_checks_for_row(board, r, dawg)
        anchor_set = set(row_anchor_cols)

        def record(word, placed):
            """placed: list of (col, ch, is_blank)."""
            if len(word) < 2 or not placed:
                return
            tiles = []
            blanks = set()
            for col, ch, is_blank in placed:
                pos = (col, r) if transposed else (r, col)
                tiles.append((pos[0], pos[1], ch))
                if is_blank:
                    blanks.add(pos)
            words_formed = [word]
            for col, ch, _ in placed:
                up, down = _dawg_cross_context(board, r, col)
                if up or down:
                    words_formed.append(up + ch + down)
            key = frozenset((t[0], t[1], t[2], (t[0], t[1]) in blanks) for t in tiles)
            if key not in moves:
                moves[key] = Move(tiles=tiles, words_formed=words_formed, blanks=blanks)

        def extend_right(word, node, col, anchor_col, placed):
            if col >= size or row[col] is None:
                if finals[node] and placed and col > anchor_col:
                    record(word, placed)
                if col >= size:
                    return
                allowed = checks[col]
                for ch, child in edges[node].items():
                    if allowed is not None and ch not in allowed:
                        continue
                    n_real = rack_counts.get(ch, 0)
                    n_blank = rack_counts.get("_", 0)
                    if n_real:
                        rack_counts[ch] = n_real - 1
                        placed.append((col, ch, False))
                        extend_right(word + ch, child, col + 1, anchor_col, placed)
                        placed.pop()
                        rack_counts[ch] = n_real
                    if n_blank:
                        rack_counts["_"] = n_blank - 1
                        placed.append((col, ch, True))
                        extend_right(word + ch, child, col + 1, anchor_col, placed)
                        placed.pop()
                        rack_counts["_"] = n_blank
            else:
                ch = row[col]
                child = edges[node].get(ch)
                if child is not None:
                    extend_right(word + ch, child, col + 1, anchor_col, placed)

        _lp_marks: List[bool] = []  # blank flags for the current left part

        def _left_placed(word, anchor_col):
            start = anchor_col - len(word)
            return [(start + i, word[i], _lp_marks[i]) for i in range(len(word))]

        def left_part(word, node, limit, anchor_col):
            # Tiles of the left part occupy cols anchor_col-len(word)..anchor_col-1.
            extend_right(
                word, node, anchor_col, anchor_col, _left_placed(word, anchor_col) if word else []
            )
            if limit > 0:
                for ch, child in edges[node].items():
                    n_real = rack_counts.get(ch, 0)
                    n_blank = rack_counts.get("_", 0)
                    if n_real:
                        rack_counts[ch] = n_real - 1
                        _lp_marks.append(False)
                        left_part(word + ch, child, limit - 1, anchor_col)
                        _lp_marks.pop()
                        rack_counts[ch] = n_real
                    if n_blank:
                        rack_counts["_"] = n_blank - 1
                        _lp_marks.append(True)
                        left_part(word + ch, child, limit - 1, anchor_col)
                        _lp_marks.pop()
                        rack_counts["_"] = n_blank

        for ac in row_anchor_cols:
            if ac > 0 and row[ac - 1] is not None:
                # Fixed left prefix: existing tiles ending at ac-1.
                start = ac - 1
                while start > 0 and row[start - 1] is not None:
                    start -= 1
                prefix = "".join(row[start:ac])
                node = 0
                ok = True
                for ch in prefix:
                    node = edges[node].get(ch)
                    if node is None:
                        ok = False
                        break
                if ok:
                    extend_right(prefix, node, ac, ac, [])
            else:
                # Count empty non-anchor squares immediately left of anchor.
                limit = 0
                c = ac - 1
                while c >= 0 and row[c] is None and c not in anchor_set:
                    limit += 1
                    c -= 1
                limit = min(limit, sum(rack_counts.values()) - 1)
                left_part("", 0, max(limit, 0), ac)


def _find_all_moves_dawg(
    board: List[List[Optional[str]]],
    rack: List[str],
    dawg: Dawg,
    first_move: bool = False,
) -> List[Move]:
    """All legal moves for *rack* on *board* — exhaustive, no budget needed."""
    moves: Dict[frozenset, Move] = {}

    rack_counts: Dict[str, int] = {}
    for t in rack:
        rack_counts[t] = rack_counts.get(t, 0) + 1

    anchors = _get_anchors(board, first_move)

    # Horizontal main words
    _dawg_scan_rows(board, rack_counts, dawg, anchors, moves, transposed=False)

    # Vertical main words: transpose board and anchor coordinates
    tboard = [list(col) for col in zip(*board)]
    tanchors = {(c, r) for (r, c) in anchors}
    _dawg_scan_rows(tboard, rack_counts, dawg, tanchors, moves, transposed=True)

    return list(moves.values())


def _with_one_supply_tile(moves: List[Move], supply: Sequence[str]) -> List[Move]:
    """The moves that take at most one tile of the supply, with its square marked.

    One search with all the letters on the rack is cheaper than a search for
    each of them, because few words have two.
    """
    allowed = []
    for move in moves:
        taken = [(r, c) for r, c, ch in move.tiles if ch in supply and (r, c) not in move.blanks]
        if len(taken) <= 1:
            move.supply_square = taken[0] if taken else None
            allowed.append(move)
    return allowed


def _collect_moves(
    board,
    rack,
    anchors,
    wordlist,
    validation_cache,
    first_move,
    lengths,
    full_perm_max_length,
    deadline,
    all_moves,
    seen_placements,
    blank_indices=None,
):
    """Run the line generator over all anchors, deduplicating placements."""
    for anchor_r, anchor_c in anchors:
        if deadline is not None and time.monotonic() > deadline:
            return
        for dr, dc in [(0, 1), (1, 0)]:  # horizontal, vertical
            moves = _generate_line_moves(
                board,
                rack,
                anchor_r,
                anchor_c,
                dr,
                dc,
                wordlist,
                validation_cache,
                first_move,
                lengths=lengths,
                full_perm_max_length=full_perm_max_length,
                deadline=deadline,
                blank_indices=blank_indices,
            )
            for move in moves:
                key = frozenset(
                    (r, c, letter, (r, c) in move.blanks) for r, c, letter in move.tiles
                )
                if key not in seen_placements:
                    seen_placements.add(key)
                    all_moves.append(move)


def find_all_moves(
    board: List[List[Optional[str]]],
    rack: List[str],
    wordlist,
    first_move: bool = False,
    mode: str = "fast",
    supply: Sequence[str] = (),
) -> List[Move]:
    """Find valid moves for the given rack on the current board.

    *supply* holds the foreign letters beside the board of a form game: a move
    may use one of them besides the rack. Only the search with a DAWG does.

    When the wordlist exposes a DAWG, the search is exhaustive and
    effectively instant — *mode* is irrelevant. Otherwise the legacy
    brute-force search runs:

    fast:   short placements (1–4 tiles, full permutations), blanks
            unused, ~FAST_TIME_BUDGET wall clock.
    strong: everything fast finds, then spends the rest of
            STRONG_TIME_BUDGET on longer placements (5–7 tiles,
            permutations capped) and blank-tile substitutions.

    This should be run via ``asyncio.run_in_executor`` on the server.
    """
    dawg = getattr(wordlist, "dawg", None)
    if dawg is not None:
        if any(sort_of(tile) for tile in rack):
            from .domino_moves import find_domino_moves  # that module builds on this one

            return find_domino_moves(board, rack, dawg, first_move)
        moves = _find_all_moves_dawg(board, [*rack, *supply], dawg, first_move)
        return _with_one_supply_tile(moves, supply) if supply else moves

    # This search lays single tiles only, so the pairs of Doomino stay on the rack
    rack = [tile for tile in rack if not sort_of(tile)]

    anchors = _get_anchors(board, first_move)
    validation_cache: Dict[str, bool] = {}
    all_moves: List[Move] = []
    seen_placements: Set[frozenset] = set()

    budget = STRONG_TIME_BUDGET if mode == "strong" else FAST_TIME_BUDGET
    deadline = time.monotonic() + budget

    plain_rack = [t for t in rack if t != "_"]
    blank_count = len(rack) - len(plain_rack)

    # Pass 1 (both modes): short placements, full permutations, no blanks.
    _collect_moves(
        board,
        plain_rack,
        anchors,
        wordlist,
        validation_cache,
        first_move,
        lengths=range(1, 5),
        full_perm_max_length=4,
        deadline=deadline,
        all_moves=all_moves,
        seen_placements=seen_placements,
    )

    if mode != "strong":
        return all_moves

    # Pass 2: longer placements — bingo hunting. Longest first so the
    # budget is spent on the highest-value words; full permutations,
    # cut off by the deadline (issue #40 tracks the real fix).
    _collect_moves(
        board,
        plain_rack,
        anchors,
        wordlist,
        validation_cache,
        first_move,
        lengths=range(7, 4, -1),
        full_perm_max_length=7,
        deadline=deadline,
        all_moves=all_moves,
        seen_placements=seen_placements,
    )

    # Pass 3: blank substitutions, common letters first, until the budget
    # runs out. Each variant rack replaces the blank(s) with a concrete
    # letter; those placements are marked and score 0.
    if blank_count > 0:
        blank_letter_sets = (
            [(a,) for a in BLANK_LETTERS]
            if blank_count == 1
            else [(a, b) for a in BLANK_LETTERS[:12] for b in BLANK_LETTERS[:12]]
        )
        for letters in blank_letter_sets:
            if time.monotonic() > deadline:
                break
            variant = plain_rack + list(letters)
            blank_indices = set(range(len(plain_rack), len(variant)))
            _collect_moves(
                board,
                variant,
                anchors,
                wordlist,
                validation_cache,
                first_move,
                lengths=range(1, 6),
                full_perm_max_length=4,
                deadline=deadline,
                all_moves=all_moves,
                seen_placements=seen_placements,
                blank_indices=blank_indices,
            )

    return all_moves


# ---------------------------------------------------------------------------
# Scoring with heuristics
# ---------------------------------------------------------------------------


def _calculate_move_score(
    board: List[List[Optional[str]]],
    move: Move,
) -> int:
    """Calculate the raw score for a move (premium squares included)."""
    total = 0
    placed_set = move.positions

    # Temporarily place tiles
    temp_board = [row[:] for row in board]
    for r, c, letter in move.tiles:
        temp_board[r][c] = letter

    # Score each unique word formed
    seen_words: Set[Tuple[Tuple[int, int], ...]] = set()
    for r, c, _ in move.tiles:
        for dr, dc in [(0, 1), (1, 0)]:
            winfo = _read_word(temp_board, r, c, dr, dc)
            if winfo is None:
                continue
            _, positions = winfo
            key = tuple(positions)
            if key in seen_words:
                continue
            seen_words.add(key)

            word_str = winfo[0]
            word_score = 0
            word_mult = 1
            for letter, (wr, wc) in zip(word_str, positions):
                if (wr, wc) in move.blanks:
                    base = 0  # blank tiles always score 0
                else:
                    base = LETTER_DISTRIBUTION.get(letter.lower(), {}).get("points", 0)
                if (wr, wc) in placed_set:
                    if (wr, wc) in TRIPLE_LETTER_SCORE:
                        base *= 3
                    elif (wr, wc) in DOUBLE_LETTER_SCORE:
                        base *= 2
                    if (wr, wc) in TRIPLE_WORD_SCORE:
                        word_mult *= 3
                    elif (wr, wc) in DOUBLE_WORD_SCORE:
                        word_mult *= 2
                word_score += base
            total += word_score * word_mult

    # Bingo bonus
    if move.pairs:
        total += 50 if len(move.tiles) >= BONUS_LETTERS else 0
    elif len(move.tiles) - (move.supply_square is not None) == RACK_SIZE:
        total += 50

    move.raw_score = total
    return total


def _rack_balance_bonus(remaining_rack: List[str]) -> float:
    """Heuristic: prefer moves that leave a balanced rack."""
    if not remaining_rack:
        return 10.0  # Used all tiles — great

    v_count = sum(1 for t in remaining_rack if t.lower() in VOWELS)

    # Ideal ratio ~40% vowels
    if len(remaining_rack) >= 2:
        ratio = v_count / len(remaining_rack)
        if 0.3 <= ratio <= 0.5:
            balance = 5.0
        elif 0.2 <= ratio <= 0.6:
            balance = 2.0
        else:
            balance = -3.0
    else:
        balance = 0.0

    # Penalize duplicate letters
    from collections import Counter

    counts = Counter(t.lower() for t in remaining_rack)
    dupes = sum(c - 1 for c in counts.values() if c > 1)
    balance -= dupes * 2.0

    return balance


def _positional_bonus(board: List[List[Optional[str]]], move: Move) -> float:
    """Heuristic: penalize moves that open premium squares for the opponent."""
    bonus = 0.0
    size = len(board)
    placed = move.positions

    # Check if this move opens a TW or DW square for the opponent
    for r, c, _ in move.tiles:
        for dr, dc in [(0, 1), (1, 0), (0, -1), (-1, 0)]:
            nr, nc = r + dr, c + dc
            if (
                0 <= nr < size
                and 0 <= nc < size
                and board[nr][nc] is None
                and (nr, nc) not in placed
            ):
                if (nr, nc) in TRIPLE_WORD_SCORE:
                    bonus -= 8.0
                elif (nr, nc) in DOUBLE_WORD_SCORE:
                    bonus -= 3.0

    # Bonus for using premium squares ourselves
    for r, c, _ in move.tiles:
        if (r, c) in TRIPLE_WORD_SCORE:
            bonus += 5.0
        elif (r, c) in DOUBLE_WORD_SCORE:
            bonus += 2.0
        elif (r, c) in TRIPLE_LETTER_SCORE:
            bonus += 1.5

    return bonus


# ---------------------------------------------------------------------------
# Move selection
# ---------------------------------------------------------------------------


def select_move(
    board: List[List[Optional[str]]],
    rack: List[str],
    wordlist,
    first_move: bool = False,
    difficulty: str = "fast",
    avoid: AbstractSet[str] = frozenset(),
    supply: Sequence[str] = (),
    claim_points: Optional[Callable[[Sequence[str]], int]] = None,
) -> Optional[Move]:
    """Find and select a move for the given mode.

    Modes: "easy" (deliberately mild — picks a mid-range move, never
    the best) and "strong" (heuristic best). Legacy names are mapped:
    easy = easy; medium, hard and fast = strong.

    No move forms a word of *avoid*, also not as a cross-word: a player has
    challenged those words.

    In a form game, *supply* holds the foreign letters beside the board, and
    *claim_points* tells what the best claim for the words of a move is worth.
    Only "strong" plays for the claims. "easy" would avoid them instead: they
    lift a word above the middle range that it picks from.

    Returns None if no valid move exists (AI should pass or exchange).
    """
    mode = {"medium": "strong", "hard": "strong", "fast": "strong"}.get(difficulty, difficulty)
    if mode not in ("easy", "strong"):
        mode = "strong"

    # For the brute-force fallback, easy only needs the quick search
    gen_mode = "fast" if mode == "easy" else "strong"
    moves = find_all_moves(board, rack, wordlist, first_move, mode=gen_mode, supply=supply)
    if avoid:
        moves = [move for move in moves if avoid.isdisjoint(move.words_formed)]

    if not moves:
        return None

    # Score all moves
    for move in moves:
        _calculate_move_score(board, move)

    if mode == "easy":
        # A plausible but modest move: random pick from the 25th–60th
        # score percentile, so the AI neither dominates nor embarrasses.
        ranked = sorted(moves, key=lambda m: m.raw_score)
        lo = int(len(ranked) * 0.25)
        hi = max(lo + 1, int(len(ranked) * 0.6))
        return random.choice(ranked[lo:hi])

    # Strong: raw score + heuristics
    for move in moves:
        if claim_points is not None:
            move.raw_score += claim_points(move.words_formed)
        remaining = rack[:]
        for tile in move.rack_tiles:
            if tile in remaining:
                remaining.remove(tile)
        move.heuristic_score = (
            move.raw_score
            + _rack_balance_bonus([letter for tile in remaining for letter in letters_of(tile)])
            + _positional_bonus(board, move)
        )

    return max(moves, key=lambda m: m.heuristic_score)
