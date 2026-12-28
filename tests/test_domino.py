"""Tests for Doomino, the game with tiles that hold a pair of letters."""

import random
import unittest
from collections import Counter

from game.ai_player import find_all_moves, select_move
from game.constants import ALL_TILES_BONUS, LETTER_DISTRIBUTION
from game.domino import BONUS_LETTERS, LYING, PAIRS, RACK, STANDING, Pair, letters_of, sort_of
from game.state import GameState
from game.word_validator import Refusal
from tests.test_form_game import AnyWord, OnlyWords


def domino_game(rack=(), wordlist=None, num_players=2):
    """A game in which the first player holds this rack; the others keep what they drew."""
    game = GameState(wordlist=wordlist or AnyWord(), num_players=num_players, domino=True)
    if rack:
        give_rack(game, 0, rack)
    return game


def give_rack(game, player, rack):
    """Only for tests that do not count the tiles: the bag does not lose these."""
    game.players[player].rack = list(rack)


def tiles_in_play(game) -> Counter:
    """All tiles of a game, each pair as its letters: they lie down or stand by chance."""
    tiles = game.tile_bag + [tile for player in game.players for tile in player.rack]
    pairs = game.laid_pairs + game.current_pairs
    in_pairs = {square for pair in pairs for square in pair.squares}
    for row in range(15):
        for col in range(15):
            if game.board[row][col] and (row, col) not in in_pairs:
                is_blank = (row, col) in game.blank_designations
                tiles.append("_" if is_blank else game.board[row][col])
    return Counter([letters_of(tile) for tile in tiles] + [pair.text for pair in pairs])


FULL_SET = tiles_in_play(domino_game())


def sorts(rack) -> Counter:
    return Counter(sort_of(tile) for tile in rack)


def lay(game, *tiles):
    """Lay each (tile, row, col) from the rack of the current player."""
    for tile, row, col in tiles:
        assert game.place_tile(row, col, game.current_player.rack.index(tile)), tile
    game.validate_current_placement()


MAJAS = [("-ma", 7, 6), ("j", 7, 8), ("-as", 7, 9)]
RACK_OF_MAJAS = ["-ma", "-as", "|st", "|is", "j", "a", "e", "o", "u"]


class TestSet(unittest.TestCase):
    def test_the_set_holds_the_letters_of_the_classic_game_without_the_foreign_ones(self):
        letters = Counter("".join(FULL_SET.elements()))
        classic = {letter: info["count"] for letter, info in LETTER_DISTRIBUTION.items()}
        self.assertEqual(letters, Counter({k: n for k, n in classic.items() if k not in "fšzž"}))
        self.assertEqual(sum(len(tile) == 2 for tile in FULL_SET.elements()), len(PAIRS))

    def test_half_of_the_pairs_lie_and_half_of_them_stand(self):
        for players in (2, 3, 4):
            game = domino_game(num_players=players)
            tiles = game.tile_bag + [tile for player in game.players for tile in player.rack]
            self.assertEqual(sorts(tiles)[LYING], sorts(tiles)[STANDING])
            for player in game.players:
                self.assertEqual(sorts(player.rack), Counter(RACK))

    def test_other_games_have_single_tiles_only(self):
        game = GameState(wordlist=AnyWord())
        self.assertEqual({len(tile) for tile in game.tile_bag + game.players[0].rack}, {1})
        self.assertEqual((game.kind, game.current_pairs), ("classic", []))


class TestPair(unittest.TestCase):
    def test_a_pair_covers_two_squares_in_its_own_direction(self):
        for tile, second in (("-ma", (7, 8)), ("|ma", (8, 7))):
            game = domino_game([tile, "a"])
            self.assertTrue(game.place_tile(7, 7, 0))
            self.assertEqual((game.board[7][7], game.board[second[0]][second[1]]), ("m", "a"))
            self.assertEqual(game.current_turn_tiles, {(7, 7), second})
            self.assertEqual(game.current_player.rack, ["a"])

    def test_both_squares_must_be_empty_and_on_the_board(self):
        game = domino_game(["-ma", "|ma"])
        self.assertFalse(game.place_tile(7, 14, 0))
        self.assertFalse(game.place_tile(14, 7, 1))
        game.board[7][8] = game.board[8][7] = "x"
        self.assertFalse(game.place_tile(7, 7, 0))
        self.assertFalse(game.place_tile(7, 7, 1))
        self.assertEqual((game.board[7][7], len(game.current_player.rack)), (None, 2))

    def test_a_tap_on_either_square_returns_the_pair(self):
        for square in ((7, 7), (8, 7)):
            game = domino_game(["|ma", "-ma"])
            game.place_tile(7, 7, 0)
            self.assertTrue(game.remove_tile(*square))
            self.assertEqual(sorted(game.current_player.rack), ["-ma", "|ma"])
            self.assertEqual((game.board[7][7], game.board[8][7]), (None, None))
            self.assertEqual((game.current_turn_tiles, game.current_pairs), (set(), []))

    def test_a_pair_moves_by_the_letter_that_the_player_holds(self):
        for held, to in (((7, 7), (7, 8)), ((7, 8), (7, 9)), ((7, 7), (3, 4))):
            with self.subTest(held=held, to=to):
                game = domino_game(["-ma", "a"])
                game.place_tile(7, 7, 0)
                self.assertTrue(game.move_tile(*held, *to))
                first = (7 + to[0] - held[0], 7 + to[1] - held[1])
                self.assertEqual([pair.squares[0] for pair in game.current_pairs], [first])
                self.assertEqual(game.current_turn_tiles, set(game.current_pairs[0].squares))
                self.assertEqual(sum(cell is not None for row in game.board for cell in row), 2)
                self.assertEqual(game.current_player.rack, ["a"])

    def test_two_pairs_that_lie_alike_change_places(self):
        game = domino_game(["-ma", "-st", "|as", "k"])
        lay(game, ("-ma", 7, 7), ("-st", 7, 9), ("|as", 9, 3), ("k", 3, 3))
        self.assertTrue(game.move_tile(7, 8, 7, 9))
        self.assertEqual("".join(game.board[7][7:11]), "stma")
        self.assertEqual([(p.text, p.col) for p in game.current_pairs[:2]], [("st", 7), ("ma", 9)])
        for other in ((9, 3), (3, 3)):  # one that stands, and a single tile
            with self.subTest(other=other):
                self.assertFalse(game.move_tile(7, 7, *other))
                self.assertFalse(game.move_tile(*other, 7, 7))
                self.assertEqual("".join(game.board[7][7:11]), "stma")
        self.assertEqual(game.current_player.rack, [])

    def test_a_pair_without_room_stays_where_it_is(self):
        game = domino_game(["-ma", "a"])
        game.place_tile(7, 0, 0)
        game.board[3][3] = "x"
        for held, to in (((7, 0), (7, 14)), ((7, 1), (7, 0)), ((7, 0), (3, 2)), ((7, 1), (3, 3))):
            with self.subTest(held=held, to=to):
                self.assertFalse(game.move_tile(*held, *to))
                self.assertEqual((game.board[7][0], game.board[7][1]), ("m", "a"))
                self.assertEqual(game.current_turn_tiles, {(7, 0), (7, 1)})
                self.assertEqual([pair.squares[0] for pair in game.current_pairs], [(7, 0)])
                self.assertEqual(game.current_player.rack, ["a"])

    def test_a_standing_pair_does_not_fit_into_a_word_that_lies(self):
        game = domino_game(["|ma", "j", "a"])
        lay(game, ("|ma", 7, 7), ("j", 7, 8), ("a", 7, 9))
        self.assertEqual(game.word_validator.refusal, Refusal.NOT_IN_LINE)

    def test_a_pass_returns_everything(self):
        game = domino_game()
        rack = sorted(game.current_player.rack)
        game.place_tile(7, 7, next(i for i, t in enumerate(game.current_player.rack) if len(t) > 1))
        game.next_player()
        self.assertEqual(sorted(game.players[0].rack), rack)
        self.assertEqual(tiles_in_play(game), FULL_SET)


class TestMove(unittest.TestCase):
    def test_a_word_of_pairs_and_single_tiles(self):
        game = domino_game(RACK_OF_MAJAS)
        lay(game, *MAJAS)
        self.assertEqual(game.calculate_turn_score(), [("MAJAS", (2 + 1 + 4 + 1 + 1) * 2)])
        self.assertTrue(game.commit_turn())
        self.assertEqual(sorts(game.players[0].rack), Counter(RACK))  # each sort is filled up
        self.assertEqual(game.laid_pairs, [Pair("ma", 7, 6, False), Pair("as", 7, 9, False)])
        self.assertEqual(game.current_pairs, [])

    def test_a_deferred_draw_fills_each_sort_up_too(self):
        game = domino_game(RACK_OF_MAJAS)
        lay(game, *MAJAS)
        game.commit_turn(settle=False)
        self.assertEqual(len(game.players[0].rack), 6)
        game.settle_move()
        self.assertEqual(sorts(game.players[0].rack), Counter(RACK))

    def test_a_sort_that_ran_out_is_not_replaced_by_another(self):
        game = domino_game(RACK_OF_MAJAS)
        game.tile_bag = [tile for tile in game.tile_bag if sort_of(tile) != LYING]
        lay(game, *MAJAS)
        game.commit_turn()
        self.assertEqual(sorts(game.players[0].rack), Counter({"": 5, STANDING: 2}))

    def test_eight_letters_bring_the_bonus(self):
        self.assertEqual(BONUS_LETTERS, 8)
        rack = ["-ma", "-as", "k", "l", "e", "u", "o"]
        tiles = [("-ma", 7, 3), ("-as", 7, 5), ("k", 7, 7), ("l", 7, 8), ("e", 7, 9)]
        game = domino_game(rack)
        lay(game, *tiles)
        self.assertEqual(game.turn_bonus, 0)
        lay(game, ("u", 7, 10))
        self.assertEqual(game.turn_bonus, ALL_TILES_BONUS)
        lay(game, ("o", 7, 11))
        self.assertEqual(game.turn_bonus, ALL_TILES_BONUS)

    def test_the_letters_of_a_pair_count_at_the_end(self):
        game = domino_game(["-ma", "j"])
        give_rack(game, 1, [])
        game.tile_bag = []
        self.assertTrue(game.is_game_over())
        game.apply_end_game_adjustment()
        self.assertEqual([player.score for player in game.players], [-(2 + 1 + 4), 7])


class TestExchange(unittest.TestCase):
    def test_every_tile_is_exchanged_for_one_of_its_sort(self):
        game = domino_game()
        rack = game.players[0].rack
        chosen = [next(i for i, tile in enumerate(rack) if sort_of(tile) == s) for s in RACK]
        self.assertTrue(game.exchange_tiles(chosen))
        self.assertEqual(sorts(game.players[0].rack), Counter(RACK))
        self.assertEqual(tiles_in_play(game), FULL_SET)

    def test_it_is_refused_when_the_bag_lacks_that_sort(self):
        game = domino_game(RACK_OF_MAJAS)
        game.tile_bag = [t for t in game.tile_bag if sort_of(t) != LYING] + ["-st"]
        self.assertFalse(game.exchange_tiles([0, 1]))
        self.assertEqual(game.players[0].rack, RACK_OF_MAJAS)
        self.assertEqual(game.current_player_idx, 0)
        self.assertTrue(game.exchange_tiles([0]))


class TestComputer(unittest.TestCase):
    def test_it_agrees_with_a_slow_search_on_random_boards(self):
        rng = random.Random(5)
        words = {"".join(rng.choices("aegks", k=rng.randint(2, 6))) for _ in range(450)}
        wordlist = OnlyWords(*words)
        with_pairs = 0
        for seed in range(8):
            board, first = _random_board(rng, wordlist) if seed else (_empty(), True)
            texts = ["".join(rng.choices("aegks", k=2)) for _ in range(4)]
            rack = ["-" + texts[0], "-" + texts[1], "|" + texts[2], "|" + texts[3]]
            rack += rng.choices("aegks", k=2) + (["_"] if seed % 2 else ["g"])
            found = find_all_moves(board, rack, wordlist, first)
            fast = {(frozenset(m.tiles), frozenset(m.blanks), frozenset(m.pairs)) for m in found}
            self.assertEqual(len(fast), len(found))
            self.assertEqual(fast, _slow_search(board, rack, wordlist, first), seed)
            with_pairs += sum(bool(m.pairs) for m in found)
        self.assertGreater(with_pairs, 100)

    def test_it_knows_the_bonus(self):
        words = OnlyWords("masinate", "masinat")
        rack = ["-ma", "-si", "n", "a", "t", "e"]
        move = select_move(_empty(), rack, words, True, "strong")
        self.assertEqual(move.words_formed[0], "masinate")
        self.assertGreater(move.raw_score, ALL_TILES_BONUS)
        words = OnlyWords("masinat")
        self.assertLess(select_move(_empty(), rack, words, True, "strong").raw_score, 50)

    def test_without_the_word_graph_it_plays_with_the_single_tiles(self):
        """The slow search knows no pairs, and took "-ma" for a letter."""

        class NoGraph:
            def is_valid_word(self, word):
                return word in ("ma", "-ma", "-maja", "maja")

        moves = find_all_moves(_empty(), ["-ma", "|ja", "m", "a"], NoGraph(), True)
        self.assertEqual({word for move in moves for word in move.words_formed}, {"ma"})

    def test_it_can_play_without_pairs(self):
        move = select_move(_empty(), ["m", "a"], OnlyWords("ma"), True, "strong")
        self.assertEqual((move.words_formed, move.pairs), (["ma"], ()))

    def test_whole_games_keep_every_tile(self):
        words = OnlyWords(*"ma maja majas sa saba as ei tala talas kas kast kala oma el la".split())
        for seed in range(6):
            random.seed(seed)
            game = domino_game(wordlist=words, num_players=2 + seed % 3)
            for turn in range(80):
                if game.game_over:
                    break
                rack = game.current_player.rack
                moves = find_all_moves(game.board, rack, words, game.first_move)
                if moves:
                    game.lay_move(random.choice(moves))
                    game.validate_current_placement()
                    self.assertIsNone(game.word_validator.refusal)
                    self.assertTrue(game.commit_turn())
                elif turn % 2 or not game.exchange_tiles([0]):
                    game.next_player()
                self.assertEqual(tiles_in_play(game), FULL_SET)
                for player in game.players:
                    self.assertLessEqual(sorts(player.rack), Counter(RACK))


def _empty():
    return [[None] * 15 for _ in range(15)]


def _random_board(rng, wordlist):
    """A board on which every run of letters is a word."""
    board, first = _empty(), True
    for _ in range(6):
        moves = find_all_moves(board, rng.choices("aegks", k=6), wordlist, first)
        if moves:
            for row, col, letter in rng.choice(moves).tiles:
                board[row][col] = letter
            first = False
    return board, first


def _slow_search(board, rack, wordlist, first):
    """Every move, by trying all words on all lines and all ways to build them."""
    found = set()
    for word in wordlist.words:
        for down in (False, True):
            tiles = [tile for tile in rack if sort_of(tile) in ("", STANDING if down else LYING)]
            for row in range(15):
                for col in range(15):
                    squares = _squares(board, word, row, col, down, wordlist, first)
                    for build in _builds(squares, tiles) if squares else ():
                        found.add(build)
    return found


def _squares(board, word, row, col, down, wordlist, first):
    """The empty squares that the word needs with their letters, or None if it cannot lie there."""
    step, side = ((1, 0), (0, 1)) if down else ((0, 1), (1, 0))

    def letter(r, c):
        return board[r][c] if 0 <= r < 15 and 0 <= c < 15 else None

    end = (row + step[0] * (len(word) - 1), col + step[1] * (len(word) - 1))
    if max(end) > 14 or letter(row - step[0], col - step[1]):
        return None
    if letter(end[0] + step[0], end[1] + step[1]):
        return None
    needed, touches = [], False
    for i, ch in enumerate(word):
        r, c = row + i * step[0], col + i * step[1]
        if letter(r, c):
            if letter(r, c) != ch:
                return None
            touches = True
            continue
        needed.append((r, c, ch))
        touches = touches or (first and (r, c) == (7, 7))
        line, (a, b) = ch, (r - side[0], c - side[1])
        while letter(a, b):
            line, a, b = letter(a, b) + line, a - side[0], b - side[1]
        a, b = r + side[0], c + side[1]
        while letter(a, b):
            line, a, b = line + letter(a, b), a + side[0], b + side[1]
        if len(line) > 1:
            touches = True
            if not wordlist.is_valid_word(line):
                return None
    return needed if touches else None


def _builds(needed, tiles, blanks=(), pairs=()):
    """All ways to cover the squares one after another."""

    def cover(i, tiles, blanks, pairs):
        if i == len(needed):
            yield frozenset(needed), frozenset(blanks), frozenset(pairs)
            return
        row, col, ch = needed[i]
        for tile in set(tiles):
            rest = list(tiles)
            rest.remove(tile)
            if tile in (ch, "_"):
                yield from cover(i + 1, rest, blanks + ((row, col),) * (tile == "_"), pairs)
            elif len(tile) > 1 and i + 1 < len(needed):
                pair = Pair(letters_of(tile), row, col, sort_of(tile) == STANDING)
                if list(zip(pair.squares, pair.text)) == [(n[:2], n[2]) for n in needed[i : i + 2]]:
                    yield from cover(i + 2, rest, blanks, pairs + (pair,))

    return cover(0, tiles, blanks, pairs)


if __name__ == "__main__":
    unittest.main()
