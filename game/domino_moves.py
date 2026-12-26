"""The moves of a rack that holds pairs of letters (game/domino.py).

This search stands apart from the one in game/ai_player.py, which the classic
game depends on. It walks along each line through the DAWG and covers one empty
square with a single tile, or two with a pair. A word may begin at any square
from which the tiles reach an anchor, a square beside a letter on the board.
"""

from typing import Dict, FrozenSet, List, Optional, Sequence, Set, Tuple

from .ai_player import Move, _dawg_cross_checks_for_row, _dawg_cross_context, _get_anchors
from .dawg import Dawg
from .domino import LYING, STANDING, Pair, letters_of, sort_of

Board = List[List[Optional[str]]]
Key = Tuple[FrozenSet, FrozenSet]


def find_domino_moves(
    board: Board, rack: Sequence[str], dawg: Dawg, first_move: bool = False
) -> List[Move]:
    """All legal moves. Two that differ only in their tiles (KA or K and A) both count."""
    anchors = _get_anchors(board, first_move)
    moves: Dict[Key, Move] = {}
    _Search(board, rack, dawg, anchors, moves, down=False).run()
    turned = [list(col) for col in zip(*board)]
    _Search(turned, rack, dawg, {(c, r) for r, c in anchors}, moves, down=True).run()
    return list(moves.values())


class _Search:
    """The search for words that lie across in *board*, which is turned for the others."""

    def __init__(
        self,
        board: Board,
        rack: Sequence[str],
        dawg: Dawg,
        anchors: Set[Tuple[int, int]],
        moves: Dict[Key, Move],
        down: bool,
    ):
        self.board, self.dawg, self.anchors, self.moves = board, dawg, anchors, moves
        self.down, self.size = down, len(board)
        self.singles: Dict[str, int] = {}
        self.pairs: Dict[str, int] = {}
        for tile in rack:
            if not sort_of(tile):
                self.singles[tile] = self.singles.get(tile, 0) + 1
            elif sort_of(tile) == (STANDING if down else LYING):
                self.pairs[letters_of(tile)] = self.pairs.get(letters_of(tile), 0) + 1

    def run(self) -> None:
        letters = sum(self.singles.values()) + 2 * sum(self.pairs.values())
        for r in range(self.size):
            columns = {c for c in range(self.size) if (r, c) in self.anchors}
            if not columns:
                continue
            self.r, self.row = r, self.board[r]
            self.checks = _dawg_cross_checks_for_row(self.board, r, self.dawg)
            # How many squares it is from each one to the next anchor, itself included
            self.way: List[Optional[int]] = [None] * (self.size + 1)
            for c in range(self.size - 1, -1, -1):
                after = self.way[c + 1]
                self.way[c] = 1 if c in columns else None if after is None else after + 1
            self.placed: List[Tuple[int, str, bool]] = []  # column, letter, whether it is a blank
            self.laid: List[Tuple[int, str]] = []  # column and letters of a pair
            for start in range(self.size):
                if start == 0 or self.row[start - 1] is None:
                    self._go(0, start, start, False, letters)

    def _go(self, node: int, start: int, col: int, touched: bool, letters: int) -> None:
        """Go on with the word from *col*; *touched* tells whether a tile lies on an anchor."""
        if col == self.size or self.row[col] is None:
            if touched and self.dawg.finals[node]:
                self._record(start, col)
        if col == self.size:
            return
        if self.row[col] is not None:
            child = self.dawg.edges[node].get(self.row[col])
            if child is not None:
                self._go(child, start, col + 1, touched, letters)
            return
        if not touched and (self.way[col] is None or self.way[col] > letters):
            return
        now = touched or self.way[col] == 1
        allowed = self.checks[col]
        for letter, child in self.dawg.edges[node].items():
            if allowed is not None and letter not in allowed:
                continue
            for tile in (letter, "_"):
                if self.singles.get(tile):
                    self.singles[tile] -= 1
                    self.placed.append((col, letter, tile == "_"))
                    self._go(child, start, col + 1, now, letters - 1)
                    self.placed.pop()
                    self.singles[tile] += 1
        if col + 1 < self.size and self.row[col + 1] is None:
            for text, count in self.pairs.items():
                child = self._after_pair(node, col, text) if count else None
                if child is not None:
                    self.pairs[text] -= 1
                    self.laid.append((col, text))
                    self.placed += [(col, text[0], False), (col + 1, text[1], False)]
                    self._go(child, start, col + 2, now or self.way[col + 1] == 1, letters - 2)
                    del self.placed[-2:]
                    self.laid.pop()
                    self.pairs[text] += 1

    def _after_pair(self, node: int, col: int, text: str) -> Optional[int]:
        for c, letter in ((col, text[0]), (col + 1, text[1])):
            if self.checks[c] is not None and letter not in self.checks[c]:
                return None
            node = self.dawg.edges[node].get(letter)
            if node is None:
                return None
        return node

    def _record(self, start: int, stop: int) -> None:
        def square(c: int) -> Tuple[int, int]:
            return (c, self.r) if self.down else (self.r, c)

        tiles = [(*square(c), letter) for c, letter, _ in self.placed]
        blanks = {square(c) for c, _, blank in self.placed if blank}
        pairs = tuple(Pair(text, *square(c), self.down) for c, text in self.laid)
        key = (frozenset((*tile, tile[:2] in blanks) for tile in tiles), frozenset(pairs))
        if key in self.moves:
            return
        own = {c: letter for c, letter, _ in self.placed}
        words = ["".join(own.get(c) or self.row[c] for c in range(start, stop))]
        for c, letter, _ in self.placed:
            above, below = _dawg_cross_context(self.board, self.r, c)
            if above or below:
                words.append(above + letter + below)
        self.moves[key] = Move(
            tiles=tiles,
            words_formed=[word for word in words if len(word) > 1],
            blanks=blanks,
            pairs=pairs,
        )
