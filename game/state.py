import copy
import random
from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Set, Tuple

from wordlist import make_wordlist

from .constants import (
    ALL_TILES_BONUS,
    DOUBLE_LETTER_SCORE,
    DOUBLE_WORD_SCORE,
    LETTER_DISTRIBUTION,
    RACK_SIZE,
    TRIPLE_LETTER_SCORE,
    TRIPLE_WORD_SCORE,
)
from .domino import BONUS_LETTERS, RACK, STANDING, Pair, letters_of, new_bag, sort_of
from .form_card import FOREIGN_LETTERS, Claim, Offer, offers_for
from .forms import FormIndex
from .word_validator import WordValidator

if TYPE_CHECKING:
    from .ai_player import Move


@dataclass
class Player:
    name: str
    score: int = 0
    rack: List[str] = None
    card_points: int = 0  # in a form game: what the claimed fields brought

    def __post_init__(self):
        if self.rack is None:
            self.rack = []

    def add_tiles(self, tiles: List[str]):
        self.rack.extend(tiles)

    def remove_tiles(self, tiles: List[str]):
        for tile in tiles:
            self.rack.remove(tile)


# What a game only reads: too large to copy, and the same before and after a move
_NOT_IN_SNAPSHOT = frozenset({"wordlist", "word_validator", "form_index"})


class GameState:
    def __init__(
        self,
        board_size: int = 15,
        num_players: int = 2,
        wordlist=None,
        form_index: Optional[FormIndex] = None,
        domino: bool = False,
    ):
        """Deal a new game. Without a *wordlist* the game loads its own, which takes seconds.

        With a *form_index* it is a form game (game/form_card.py), with
        *domino* it is Doomino (game/domino.py), and without both it is classic
        Scrabble.
        """
        if not 2 <= num_players <= 4:
            raise ValueError("num_players must be between 2 and 4")
        self.board_size = board_size
        self.board: List[List[Optional[str]]] = [
            [None for _ in range(board_size)] for _ in range(board_size)
        ]
        self.players = [Player(f"Player {i + 1}") for i in range(num_players)]
        self.current_player_idx = 0
        self.current_turn_tiles: Set[Tuple[int, int]] = set()
        self.blank_designations: Dict[Tuple[int, int], str] = {}
        self.consecutive_passes = 0
        self.game_over = False
        self._end_game_applied = False
        self.end_game_details: List[Dict] = []  # for the breakdown of the result
        self.first_move = True
        # Whose new tiles are still in the bag, and how many (see commit_turn)
        self._deferred_draw_player_idx: Optional[int] = None
        self._deferred_draw_count = 0
        self.wordlist = wordlist if wordlist is not None else make_wordlist()
        self.word_validator = WordValidator(self.wordlist)
        self.kind = "domino" if domino else "classic" if form_index is None else "forms"
        self.form_index = form_index
        # The claimed fields of both cards of a form game; the cards are common to all players
        self.form_card: Dict[str, Claim] = {}
        # The foreign letters that still lie beside the board
        self.supply: List[str] = [] if form_index is None else list(FOREIGN_LETTERS)
        # In Doomino: the pairs of this turn and those of the moves before
        self.current_pairs: List[Pair] = []
        self.laid_pairs: List[Pair] = []
        self.tile_bag = new_bag() if domino else self._create_tile_bag()
        self._initialize_game()

    def snapshot(self) -> Dict[str, Any]:
        """The state of the game now, for ``restore``.

        It holds every attribute that is not excluded by name, so that a new
        one cannot be forgotten: a move that is taken back leaves no trace.
        """
        state = {k: v for k, v in vars(self).items() if k not in _NOT_IN_SNAPSHOT}
        return copy.deepcopy(state)

    def restore(self, snapshot: Dict[str, Any]):
        """Return to the state of the snapshot, which stays usable."""
        vars(self).update(copy.deepcopy(snapshot))
        self.validate_current_placement()  # the validator remembers the last tiles

    @property
    def current_player(self) -> Player:
        return self.players[self.current_player_idx]

    @property
    def letters_in_bag(self) -> int:
        """How many letters the bag holds; a pair of Doomino has two."""
        return sum(len(letters_of(tile)) for tile in self.tile_bag)

    def _create_tile_bag(self) -> List[str]:
        """Create and shuffle the initial tile bag."""
        tiles = []
        for letter, info in LETTER_DISTRIBUTION.items():
            tiles.extend([letter] * (info["count"] - self.supply.count(letter)))
        random.shuffle(tiles)
        return tiles

    def _initialize_game(self):
        """Set up the initial game state."""
        for player in self.players:
            self._draw_tiles(player, RACK_SIZE)

    def _next_tiles(self, player: Player, count: int) -> List[str]:
        """The tiles that a player draws next; in Doomino, what each sort on the rack lacks."""
        if self.kind != "domino":
            return self.tile_bag[:count]
        tiles = []
        for sort, full in RACK.items():
            missing = full - sum(sort_of(tile) == sort for tile in player.rack)
            in_bag = [tile for tile in self.tile_bag if sort_of(tile) == sort]
            tiles += in_bag[: max(0, missing)]
        return tiles

    def _draw_tiles(self, player: Player, count: int) -> List[str]:
        """Draw tiles from the bag for a player."""
        drawn = self._next_tiles(player, count)
        for tile in drawn:
            self.tile_bag.remove(tile)
        player.add_tiles(drawn)
        return drawn

    def _get_letter_score(self, letter: str, row: int, col: int) -> int:
        """Calculate score for a single letter considering premium squares.

        Only applies letter premium multipliers to tiles placed this turn.
        Tiles already on the board use their base point value.
        Blank tiles always score 0 points regardless of premium squares.
        """
        pos = (row, col)

        # Blank tiles always score 0, even on premium squares
        if pos in self.blank_designations:
            return 0

        base_score = LETTER_DISTRIBUTION[letter.lower()]["points"]

        # Only apply letter premium squares for newly placed tiles
        if pos in self.current_turn_tiles:
            if pos in TRIPLE_LETTER_SCORE:
                return base_score * 3
            elif pos in DOUBLE_LETTER_SCORE:
                return base_score * 2
        return base_score

    def _calculate_word_score(self, word_info: Tuple[str, List[Tuple[int, int]]]) -> int:
        """Calculate score for a word including premium squares."""
        word, positions = word_info
        word_multiplier = 1
        word_score = 0

        # Calculate letter scores and collect word multipliers
        for letter, (row, col) in zip(word, positions):
            word_score += self._get_letter_score(letter, row, col)
            pos = (row, col)

            # Only apply premium squares for newly placed tiles
            if pos in self.current_turn_tiles:
                if pos in TRIPLE_WORD_SCORE:
                    word_multiplier *= 3
                elif pos in DOUBLE_WORD_SCORE:
                    word_multiplier *= 2

        return word_score * word_multiplier

    def place_tile(
        self, row: int, col: int, tile_idx: int, designated_letter: Optional[str] = None
    ) -> bool:
        """Place a tile from the current player's rack onto the board.

        For blank tiles, *designated_letter* must be provided so the board
        stores the chosen letter (for word validation) and the position is
        recorded in ``blank_designations`` (for scoring at 0 points).

        The first letter of a pair comes to (row, col), and the second one to
        the right or below, as the tile says.
        """
        if self.board[row][col] is not None:
            return False

        letter = self.current_player.rack[tile_idx]
        if sort_of(letter):
            return self._place_pair(row, col, tile_idx)

        if letter == "_":
            if designated_letter is None:
                return False
            self.board[row][col] = designated_letter.lower()
            self.blank_designations[(row, col)] = designated_letter.lower()
        else:
            self.board[row][col] = letter

        self.current_player.rack.pop(tile_idx)
        self.current_turn_tiles.add((row, col))
        return True

    def _place_pair(self, row: int, col: int, tile_idx: int) -> bool:
        tile = self.current_player.rack[tile_idx]
        pair = Pair(letters_of(tile), row, col, sort_of(tile) == STANDING)
        r, c = pair.squares[1]
        if r >= self.board_size or c >= self.board_size or self.board[r][c] is not None:
            return False
        for (r, c), letter in zip(pair.squares, pair.text):
            self.board[r][c] = letter
        self.current_player.rack.pop(tile_idx)
        self.current_turn_tiles.update(pair.squares)
        self.current_pairs.append(pair)
        return True

    @property
    def supply_square(self) -> Optional[Tuple[int, int]]:
        """Where a tile of the supply lies in this turn's placement, if one does.

        In a form game no rack ever holds a foreign letter, so such a tile can
        only come from the supply, unless it is a blank.
        """
        if self.form_index is None:
            return None
        for row, col in self.current_turn_tiles:
            if (row, col) not in self.blank_designations and self.board[row][
                col
            ] in FOREIGN_LETTERS:
                return row, col
        return None

    def place_supply_tile(self, row: int, col: int, letter: str) -> bool:
        """Place a foreign letter from beside the board, at most one in a turn."""
        if self.board[row][col] is not None or letter not in self.supply:
            return False
        if self.supply_square is not None:
            return False
        self.supply.remove(letter)
        self.board[row][col] = letter
        self.current_turn_tiles.add((row, col))
        return True

    def lay_move(self, move: "Move"):
        """Put the tiles of a move that the computer found on the board."""
        of_pairs = set()
        for pair in move.pairs:
            self.place_tile(pair.row, pair.col, self.current_player.rack.index(pair.tile))
            of_pairs.update(pair.squares)
        for row, col, letter in move.tiles:
            if (row, col) in of_pairs:
                continue
            rack = self.current_player.rack
            if (row, col) == move.supply_square:
                self.place_supply_tile(row, col, letter)
            elif (row, col) in move.blanks:
                self.place_tile(row, col, rack.index("_"), designated_letter=letter)
            else:
                self.place_tile(row, col, rack.index(letter))

    def remove_tile(self, row: int, col: int) -> bool:
        """Take a tile of this turn from the board, back to where it came from.

        A blank returns to the rack as ``'_'``, a tile of the supply returns to
        the supply, and either square of a pair returns the whole pair.
        """
        if (row, col) not in self.current_turn_tiles:
            return False
        for pair in self.current_pairs:
            if (row, col) in pair.squares:
                for r, c in pair.squares:
                    self.board[r][c] = None
                self.current_turn_tiles.difference_update(pair.squares)
                self.current_pairs.remove(pair)
                self.current_player.rack.append(pair.tile)
                return True

        if (row, col) == self.supply_square:
            self.supply.append(self.board[row][col])
            self.supply.sort(key=FOREIGN_LETTERS.index)
        elif (row, col) in self.blank_designations:
            self.current_player.rack.append("_")
            del self.blank_designations[(row, col)]
        else:
            self.current_player.rack.append(self.board[row][col])

        self.board[row][col] = None
        self.current_turn_tiles.remove((row, col))
        return True

    def move_tile(self, row: int, col: int, to_row: int, to_col: int) -> bool:
        """Take a tile of this turn from one square to another.

        A blank keeps its letter. A pair moves so that the letter at (row, col)
        comes to the new square. If another tile of this turn lies there, the
        two change places. A tile that finds no room stays where it is.
        """
        if (row, col) not in self.current_turn_tiles:
            return False
        pair, other = self._pair_at(row, col), self._pair_at(to_row, to_col)
        is_itself = (row, col) == (to_row, to_col) or (pair is not None and pair == other)
        if (to_row, to_col) in self.current_turn_tiles and not is_itself:
            return self._swap_tiles((row, col), (to_row, to_col), pair, other)

        letter = self.board[row][col]
        of_supply = (row, col) == self.supply_square
        blank_letter = self.blank_designations.get((row, col))
        old_row, old_col = pair.squares[0] if pair else (row, col)

        def lay(at_row: int, at_col: int) -> bool:
            if min(at_row, at_col) < 0 or max(at_row, at_col) >= self.board_size:
                return False
            if of_supply:
                return self.place_supply_tile(at_row, at_col, letter)
            last = len(self.current_player.rack) - 1  # remove_tile put it there
            return self.place_tile(at_row, at_col, last, designated_letter=blank_letter)

        self.remove_tile(row, col)
        if lay(old_row + to_row - row, old_col + to_col - col):
            return True
        lay(old_row, old_col)
        return False

    def _pair_at(self, row: int, col: int) -> Optional[Pair]:
        """The pair of this turn that covers this square."""
        return next((pair for pair in self.current_pairs if (row, col) in pair.squares), None)

    def _swap_tiles(
        self,
        first: Tuple[int, int],
        second: Tuple[int, int],
        first_pair: Optional[Pair],
        second_pair: Optional[Pair],
    ) -> bool:
        """Let two tiles of this turn change places, if they have the same shape."""
        if first_pair is None and second_pair is None:
            squares = [(first, second)]
        elif first_pair and second_pair and first_pair.down == second_pair.down:
            squares = list(zip(first_pair.squares, second_pair.squares))
            texts = {first_pair: second_pair.text, second_pair: first_pair.text}
            self.current_pairs = [
                pair._replace(text=texts.get(pair, pair.text)) for pair in self.current_pairs
            ]
        else:
            return False
        for (r1, c1), (r2, c2) in squares:
            self.board[r1][c1], self.board[r2][c2] = self.board[r2][c2], self.board[r1][c1]
        blanks = self.blank_designations
        letters = {second: blanks.pop(first, None), first: blanks.pop(second, None)}
        blanks.update({square: letter for square, letter in letters.items() if letter})
        return True

    def validate_current_placement(self) -> dict:
        """Validate the current turn's word placements."""
        return self.word_validator.validate_placement(
            self.board, self.current_turn_tiles, self.first_move
        )

    @property
    def _rack_tiles_placed(self) -> int:
        """How many tiles of this turn's placement come from the rack."""
        of_supply = self.supply_square is not None
        return len(self.current_turn_tiles) - of_supply - len(self.current_pairs)

    @property
    def turn_bonus(self) -> int:
        """The bonus for placing a whole rack of tiles in one turn; in Doomino for eight letters."""
        if self.kind == "domino":
            return ALL_TILES_BONUS if len(self.current_turn_tiles) >= BONUS_LETTERS else 0
        return ALL_TILES_BONUS if self._rack_tiles_placed == RACK_SIZE else 0

    def form_offers(self) -> List[Offer]:
        """The fields that the current player can claim for a valid placement, best first."""
        if self.form_index is None or not self.current_turn_tiles:
            return []
        if not self.word_validator.is_placement_valid():
            return []
        words = self.word_validator.words_of_turn(self.board, self.current_turn_tiles)
        return offers_for([word for word, _ in words], self.form_card, self.form_index)

    def calculate_turn_score(self) -> List[Tuple[str, int]]:
        """Score each word of the current placement without committing.

        Returns (word, score) pairs, or an empty list if the placement is
        invalid. The bonus for using all tiles is not a word: see turn_bonus.
        """
        if not self.word_validator.is_placement_valid():
            return []
        return self._score_words()

    def force_calculate_turn_score(self) -> List[Tuple[str, int]]:
        """Score each word of the placement, whether or not the dictionary knows it.

        Used for forced commits when players agree to override the dictionary.
        Structural rules (center square, connectivity, continuous line) are
        still strictly enforced — disconnected tiles are never allowed.
        """
        if not self.current_turn_tiles or self.word_validator.structure_refusal(
            self.board, self.current_turn_tiles, self.first_move
        ):
            return []
        return self._score_words()

    def _score_words(self) -> List[Tuple[str, int]]:
        words = self.word_validator.words_of_turn(self.board, self.current_turn_tiles)
        return [(word.upper(), self._calculate_word_score((word, pos))) for word, pos in words]

    def commit_turn(
        self, force: bool = False, settle: bool = True, claim: Optional[str] = None
    ) -> bool:
        """Commit the current turn.

        Args:
            force: If True, bypass word validity checks (players agreed
                   to override the dictionary). Structural placement rules
                   (connectivity, center square) are still enforced.
            settle: If False, the move can still be taken back, and what would
                   be lost by that waits for ``settle_move``: the player draws
                   no tiles, because nobody can unsee them, and the game does
                   not end.
            claim: The field that the player claims, one of ``form_offers``.
                   With any other field nothing is committed.
        """
        if force:
            breakdown = self.force_calculate_turn_score()
        else:
            breakdown = self.calculate_turn_score()
        if not breakdown and self.current_turn_tiles:
            return False
        if not self.current_turn_tiles:
            return False

        turn_score = sum(score for _, score in breakdown) + self.turn_bonus
        if claim is not None:
            offer = next((offer for offer in self.form_offers() if offer.field == claim), None)
            if offer is None:
                return False
            self.form_card[offer.field] = Claim(self.current_player_idx, offer.word)
            self.current_player.card_points += offer.points
            turn_score += offer.points

        # Update player's score
        self.current_player.score += turn_score

        self._deferred_draw_player_idx = self.current_player_idx
        self._deferred_draw_count = self._rack_tiles_placed

        # Clear current turn tiles (blank designations persist on the board)
        self.current_turn_tiles.clear()
        self.laid_pairs += self.current_pairs
        self.current_pairs = []

        # A successful placement resets the consecutive pass counter
        self.consecutive_passes = 0
        self.first_move = False

        # Switch to next player
        self.current_player_idx = (self.current_player_idx + 1) % len(self.players)
        if settle:
            self.settle_move()
        return True

    def settle_move(self):
        """The last move stands: its player draws the new tiles, and it can end the game."""
        if self._deferred_draw_player_idx is None:
            return
        ends_game = self.last_move_ends_game
        self._draw_tiles(self.players[self._deferred_draw_player_idx], self._deferred_draw_count)
        self._deferred_draw_player_idx = None
        self._deferred_draw_count = 0
        if ends_game:
            self.game_over = True
            self.apply_end_game_adjustment()

    @property
    def last_move_ends_game(self) -> bool:
        """Whether the game is over once the last move is settled.

        Only the rack of its player counts. The next player may meanwhile have
        laid the last tile of the own rack, but that move is not submitted yet.
        """
        idx = self._deferred_draw_player_idx
        return idx is not None and not self.tile_bag and not self.players[idx].rack

    def next_player(self):
        """Skip to the next player's turn (pass)."""
        for row, col in list(self.current_turn_tiles):
            self.remove_tile(row, col)

        # Track consecutive passes — game ends if all players pass in a row
        self.consecutive_passes += 1
        if self.consecutive_passes >= len(self.players):
            self.game_over = True
            self.apply_end_game_adjustment()

        # Switch to next player
        self.current_player_idx = (self.current_player_idx + 1) % len(self.players)

    @property
    def pass_ends_game(self) -> bool:
        """Whether one more pass completes a full round of passes and ends the game."""
        return not self.game_over and self.consecutive_passes + 1 >= len(self.players)

    def apply_end_game_adjustment(self):
        """Apply end-game score adjustment for remaining tiles.

        The player who emptied their rack receives the sum of all opponents'
        remaining tile values. Each player with tiles remaining has the total
        point value of those tiles subtracted from their score. If no player
        has an empty rack, each player simply loses their remaining tile values.

        Safe to call only once — guarded by ``_end_game_applied``.
        """
        if self._end_game_applied:
            return
        self._end_game_applied = True

        # Find the player(s) with empty racks
        empty_rack_players = [p for p in self.players if len(p.rack) == 0]

        # Calculate remaining tile values for each player
        remaining_values: List[int] = []
        total_remaining = 0
        for player in self.players:
            letters = [letter for tile in player.rack for letter in letters_of(tile)]
            value = sum(LETTER_DISTRIBUTION[letter.lower()]["points"] for letter in letters)
            remaining_values.append(value)
            total_remaining += value

        for player, value in zip(self.players, remaining_values):
            detail = {
                "name": player.name,
                "word_score": player.score,
                "tile_deduction": 0,
                "tile_bonus": 0,
            }
            if len(player.rack) > 0:
                detail["tile_deduction"] = -value
                player.score -= value
            if len(empty_rack_players) == 1 and player in empty_rack_players:
                detail["tile_bonus"] = total_remaining
                player.score += total_remaining
            detail["final_score"] = player.score
            self.end_game_details.append(detail)

    def can_exchange(self, tile_indices: List[int]) -> bool:
        """Whether the current player may exchange these tiles of the rack.

        The bag must hold at least 7 letters, and no tile of this turn may lie
        on the board. In Doomino a tile comes back as one of its sort, so the
        bag must hold enough of each. The tiles that another player still draws
        for the last move do not count.
        """
        rack = self.current_player.rack
        if self.current_turn_tiles or not tile_indices:
            return False
        if len(set(tile_indices)) != len(tile_indices):
            return False
        if not all(0 <= idx < len(rack) for idx in tile_indices):
            return False

        bag = self.tile_bag[:]
        if self._deferred_draw_player_idx is not None:
            waiting = self.players[self._deferred_draw_player_idx]
            for tile in self._next_tiles(waiting, self._deferred_draw_count):
                bag.remove(tile)
        if sum(len(letters_of(tile)) for tile in bag) < 7:
            return False
        if self.kind == "domino":
            wanted = Counter(sort_of(rack[idx]) for idx in tile_indices)
            return wanted <= Counter(sort_of(tile) for tile in bag)
        return True

    def exchange_tiles(self, tile_indices: List[int]) -> bool:
        """Exchange tiles from the current player's rack with the tile bag.

        The player forfeits their turn. ``can_exchange`` tells when that is allowed.

        Args:
            tile_indices: Indices into the current player's rack to exchange.

        Returns:
            True if the exchange succeeded, False otherwise.
        """
        if not self.can_exchange(tile_indices):
            return False

        rack = self.current_player.rack
        # Remove tiles from rack in reverse order to preserve indices
        old_tiles = []
        for idx in sorted(tile_indices, reverse=True):
            old_tiles.append(rack.pop(idx))

        # Draw the same number of new tiles
        self._draw_tiles(self.current_player, len(old_tiles))

        # Return old tiles to the bag and shuffle
        self.tile_bag.extend(old_tiles)
        random.shuffle(self.tile_bag)

        # An exchange is a move, so the passes before it no longer count
        self.consecutive_passes = 0

        # Switch to next player
        self.current_player_idx = (self.current_player_idx + 1) % len(self.players)
        return True

    def is_game_over(self) -> bool:
        """Check if the game is over."""
        return len(self.tile_bag) == 0 and any(len(player.rack) == 0 for player in self.players)
