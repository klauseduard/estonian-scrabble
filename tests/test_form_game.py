"""Tests for the form game: the supply of foreign letters and the card with the forms."""

import json
import os
import random
import unittest
from collections import Counter

from game.ai_player import find_all_moves, select_move
from game.constants import ALL_TILES_BONUS, LETTER_DISTRIBUTION
from game.dawg import Dawg
from game.form_card import (
    _RAREST_FIRST,
    FIELD_POINTS,
    FOREIGN_LETTERS,
    Claim,
    Offer,
    offers_for,
)
from game.forms import FIELDS, FormIndex, Reading
from game.state import GameState


class AnyWord:
    """A word list that knows every word."""

    def is_valid_word(self, word):
        return True


class OnlyWords:
    def __init__(self, *words):
        self.words = set(words)
        self.dawg = Dawg.build(sorted(words))

    def is_valid_word(self, word):
        return word.lower() in self.words


CASES = FormIndex.build(
    {
        "maja": {Reading("maja", f"sg {case}") for case in ("n", "g", "p")},
        "majaga": {Reading("maja", "sg kom")},
        "majas": {Reading("maja", "sg in")},
        "majast": {Reading("maja", "sg el")},
        "majja": {Reading("maja", "adt")},
        "saba": {Reading("saba", f"sg {case}") for case in ("n", "g", "p")},
        "loeti": {Reading("lugema", "ti")},
        "loeb": {Reading("lugema", "b")},
        "loeks": {Reading("lugema", "ks"), Reading("lood", "sg tr")},
    }
)


def give_racks(game, racks):
    """Give the players these racks, and the rest an empty one; the other tiles are in the bag."""
    for player in game.players:
        game.tile_bag.extend(player.rack)
        player.rack = []
    for player, letters in zip(game.players, racks):
        player.rack = list(letters)
        for letter in letters:
            game.tile_bag.remove(letter)


def form_game(rack="", other_rack="", wordlist=None) -> GameState:
    """A form game with the given racks."""
    game = GameState(wordlist=wordlist or AnyWord(), form_index=CASES)
    give_racks(game, (rack, other_rack))
    return game


def lay(game, word, row=7, col=7, down=False):
    """Lay the word from the rack, and what the rack lacks from the supply."""
    for i, letter in enumerate(word):
        square = (row + i, col) if down else (row, col + i)
        if game.board[square[0]][square[1]] is not None:
            continue
        if letter in game.current_player.rack:
            assert game.place_tile(*square, game.current_player.rack.index(letter))
        else:
            assert game.place_supply_tile(*square, letter)
    game.validate_current_placement()


def all_tiles(game) -> Counter:
    """Every tile of the game, wherever it is."""
    tiles = Counter(game.tile_bag) + Counter(game.supply)
    for player in game.players:
        tiles += Counter(player.rack)
    for r, row in enumerate(game.board):
        for c, letter in enumerate(row):
            if letter is not None:
                tiles["_" if (r, c) in game.blank_designations else letter] += 1
    return tiles


FULL_SET = Counter({letter: info["count"] for letter, info in LETTER_DISTRIBUTION.items()})


class TestClassicGame(unittest.TestCase):
    """Without the index the game is the one that everybody knows."""

    def test_a_recorded_game_gives_the_same_scores(self):
        path = os.path.join(os.path.dirname(__file__), "classic_game.json")
        with open(path, encoding="utf-8") as f:
            record = json.load(f)
        game = GameState(wordlist=AnyWord())
        bag = list(record["bag"])
        game.players[0].rack, game.players[1].rack, game.tile_bag = bag[:7], bag[7:14], bag[14:]
        for move in record["moves"]:
            if move.get("pass"):
                game.next_player()
            else:
                for row, col, letter, blank in move["tiles"]:
                    idx = game.current_player.rack.index("_" if blank else letter)
                    game.place_tile(row, col, idx, designated_letter=letter if blank else None)
                game.validate_current_placement()
                self.assertEqual([list(w) for w in game.calculate_turn_score()], move["words"])
                self.assertEqual(game.turn_bonus, move["bonus"])
                self.assertTrue(game.commit_turn())
            self.assertEqual([p.score for p in game.players], move["scores"])
        self.assertTrue(game.game_over)

    def test_it_has_no_supply_and_no_offers(self):
        game = GameState(wordlist=AnyWord())
        self.assertEqual(game.supply, [])
        self.assertEqual(all_tiles(game), FULL_SET)
        self.assertEqual(len(game.tile_bag), 102 - 14)
        game.players[0].rack = list("maja")
        lay(game, "maja")
        self.assertEqual(game.form_offers(), [])
        self.assertFalse(game.place_supply_tile(0, 0, "š"))


class TestSupply(unittest.TestCase):
    def test_the_foreign_letters_lie_beside_the_board_and_not_in_the_bag(self):
        game = GameState(wordlist=AnyWord(), form_index=CASES)
        self.assertEqual(game.supply, ["f", "š", "z", "ž"])
        self.assertEqual(len(game.tile_bag) + 14, 98)
        self.assertEqual(all_tiles(game), FULL_SET)

    def test_a_supply_tile_scores_and_is_gone(self):
        game = form_game("okk")
        lay(game, "šokk")
        self.assertEqual(game.calculate_turn_score(), [("ŠOKK", 26)])
        self.assertTrue(game.commit_turn())
        self.assertEqual(game.supply, ["f", "z", "ž"])
        self.assertEqual(all_tiles(game), FULL_SET)

    def test_one_move_takes_one_supply_tile(self):
        game = form_game("a")
        self.assertTrue(game.place_supply_tile(7, 7, "š"))
        self.assertFalse(game.place_supply_tile(7, 8, "f"))
        self.assertEqual(game.supply, ["f", "z", "ž"])

    def test_the_supply_holds_only_what_is_left_of_it(self):
        game = form_game("a")
        self.assertFalse(game.place_supply_tile(7, 7, "a"))
        game.supply.remove("š")
        self.assertFalse(game.place_supply_tile(7, 7, "š"))

    def test_a_taken_back_tile_returns_to_the_supply_and_not_to_the_rack(self):
        game = form_game("okk")
        lay(game, "šokk")
        self.assertTrue(game.remove_tile(7, 7))
        self.assertEqual(game.supply, ["f", "š", "z", "ž"])
        self.assertEqual(sorted(game.current_player.rack), [])
        self.assertTrue(game.place_supply_tile(7, 7, "z"))

    def test_a_tile_of_the_supply_moves_to_another_square(self):
        game = form_game("okk")
        lay(game, "šokk")
        self.assertTrue(game.move_tile(7, 7, 3, 3))
        self.assertEqual((game.board[7][7], game.board[3][3]), (None, "š"))
        self.assertEqual(game.supply, ["f", "z", "ž"])
        self.assertEqual(game.supply_square, (3, 3))

    def test_a_tile_of_the_supply_changes_places_with_one_of_the_rack(self):
        game = form_game("okk")
        lay(game, "šokk")
        self.assertTrue(game.move_tile(7, 7, 7, 8))
        self.assertEqual((game.board[7][7], game.board[7][8]), ("o", "š"))
        self.assertEqual(game.supply_square, (7, 8))
        self.assertTrue(game.remove_tile(7, 8))
        self.assertEqual(game.supply, ["f", "š", "z", "ž"])

    def test_a_pass_with_tiles_on_the_board_returns_the_tile_too(self):
        game = form_game("okk")
        lay(game, "šokk")
        game.next_player()
        self.assertEqual(game.supply, ["f", "š", "z", "ž"])
        self.assertEqual(sorted(game.players[0].rack), ["k", "k", "o"])
        self.assertEqual(all_tiles(game), FULL_SET)

    def test_a_blank_that_stands_for_a_foreign_letter_goes_back_to_the_rack(self):
        game = form_game("_a")
        game.place_tile(7, 7, 0, designated_letter="š")
        self.assertTrue(game.place_supply_tile(7, 8, "f"))
        game.remove_tile(7, 7)
        self.assertEqual(sorted(game.current_player.rack), ["_", "a"])

    def test_six_rack_tiles_and_a_supply_tile_give_no_bonus(self):
        game = form_game("okolaad")
        for i, letter in enumerate("okolaa"):
            game.place_tile(7, 8 + i, game.current_player.rack.index(letter))
        game.place_supply_tile(7, 7, "š")
        self.assertEqual(game.turn_bonus, 0)

    def test_a_whole_rack_and_a_supply_tile_give_the_bonus(self):
        game = form_game("okolaad")
        lay(game, "šokolaad", col=4)
        self.assertEqual(game.turn_bonus, ALL_TILES_BONUS)
        self.assertTrue(game.commit_turn())
        self.assertEqual(len(game.players[0].rack), 7)
        self.assertEqual(all_tiles(game), FULL_SET)

    def test_the_new_tiles_replace_only_those_of_the_rack(self):
        for settle in (False, True):
            game = form_game("okkaeiu")
            lay(game, "šokk")
            game.commit_turn(settle=settle)
            game.settle_move()
            self.assertEqual(len(game.players[0].rack), 7)


class TestOffers(unittest.TestCase):
    def test_a_word_offers_each_of_its_cases(self):
        offers = offers_for(["maja"], {}, CASES)
        self.assertEqual({o.field for o in offers}, {"n", "g", "p"})

    def test_a_claimed_case_is_not_offered_again(self):
        self.assertEqual(offers_for(["majaga"], {"kom"}, CASES), [])

    def test_the_best_offer_comes_first(self):
        offers = offers_for(["maja", "majas", "majaga"], {}, CASES)
        self.assertEqual([o.field for o in offers][:2], ["kom", "in"])
        self.assertEqual(offers[0], Offer("kom", "majaga", 15))

    def test_a_verb_offers_the_forms_that_stand_on_the_card(self):
        offers = offers_for(["loeti"], {}, CASES)
        self.assertEqual([(o.field, o.points) for o in offers], [("impersonal", 15), ("past", 10)])
        self.assertEqual(offers_for(["loeb"], {}, CASES), [Offer("3sg", "loeb", 10)])

    def test_of_two_with_the_same_points_the_rarer_one_comes_first(self):
        """Whoever plays "loeks" means the verb, and the translative is easier to get later."""
        offers = offers_for(["loeks"], {}, CASES)
        self.assertEqual([(o.field, o.points) for o in offers], [("conditional", 15), ("tr", 15)])

    def test_an_unknown_word_offers_nothing(self):
        self.assertEqual(offers_for(["ja", "xyz"], {}, CASES), [])

    def test_every_field_has_points_and_a_rank(self):
        self.assertEqual(set(FIELD_POINTS), set(FIELDS))
        self.assertEqual(sorted(_RAREST_FIRST), sorted(FIELDS))


class TestClaim(unittest.TestCase):
    def test_a_claim_adds_its_points_and_fills_the_card(self):
        game = form_game("majagasu")
        lay(game, "majaga")
        points = sum(score for _, score in game.calculate_turn_score())
        self.assertTrue(game.commit_turn(claim="kom"))
        self.assertEqual(game.players[0].score, points + 15)
        self.assertEqual(game.form_card, {"kom": Claim(0, "majaga")})

    def test_a_move_without_a_claim_leaves_the_card_alone(self):
        game = form_game("majaga")
        lay(game, "majaga")
        points = sum(score for _, score in game.calculate_turn_score())
        game.commit_turn()
        self.assertEqual((game.players[0].score, game.form_card), (points, {}))

    def test_a_case_that_the_move_does_not_offer_is_refused(self):
        game = form_game("majaga")
        lay(game, "majaga")
        self.assertFalse(game.commit_turn(claim="in"))
        self.assertEqual(game.players[0].score, 0)
        self.assertEqual(len(game.current_turn_tiles), 6)

    def test_the_word_that_grew_offers_its_new_case(self):
        game = form_game("maja", "ga")
        lay(game, "maja")
        game.commit_turn(claim="n")
        lay(game, "majaga")
        self.assertEqual([o.field for o in game.form_offers()], ["kom"])

    def test_what_one_player_has_claimed_is_locked_for_the_others(self):
        game = form_game("maja", "sab")
        lay(game, "maja")
        game.commit_turn(claim="n")
        lay(game, "saba", row=4, col=8, down=True)
        self.assertEqual({o.field for o in game.form_offers()}, {"g", "p"})
        self.assertFalse(game.commit_turn(claim="n"))
        self.assertTrue(game.commit_turn(claim="g"))
        self.assertEqual(game.form_card, {"n": Claim(0, "maja"), "g": Claim(1, "saba")})
        self.assertEqual([player.card_points for player in game.players], [5, 5])

    def test_a_crossing_word_offers_its_case_too(self):
        game = form_game("maja", "sab")
        lay(game, "maja")
        game.commit_turn()
        lay(game, "saba", row=4, col=8, down=True)
        self.assertEqual({o.word for o in game.form_offers()}, {"saba"})

    def test_an_invalid_placement_offers_nothing(self):
        game = form_game("majaga", wordlist=OnlyWords("ma"))
        lay(game, "majaga")
        self.assertEqual(game.form_offers(), [])

    def test_the_claim_counts_before_the_tiles_that_are_left(self):
        game = form_game("majaga", "aa")
        game.tile_bag.clear()
        lay(game, "majaga")
        points = sum(score for _, score in game.calculate_turn_score())
        game.commit_turn(claim="kom")
        self.assertTrue(game.game_over)
        self.assertEqual(game.players[0].score, points + 15 + 2)


class TestComputer(unittest.TestCase):
    def test_it_finds_the_words_that_need_a_supply_tile(self):
        words = OnlyWords("šokk", "kok")
        board = [[None] * 15 for _ in range(15)]
        moves = find_all_moves(board, list("kok"), words, True, supply=["š"])
        with_supply = [m for m in moves if "šokk" in m.words_formed]
        self.assertTrue(with_supply)
        for move in with_supply:
            self.assertEqual({(r, c) for r, c, ch in move.tiles if ch == "š"}, {move.supply_square})
        self.assertFalse(
            any("šokk" in m.words_formed for m in find_all_moves(board, list("kok"), words, True))
        )

    def test_it_uses_one_supply_tile_at_most(self):
        words = OnlyWords("žof", "šof", "of")
        board = [[None] * 15 for _ in range(15)]
        moves = find_all_moves(board, list("o"), words, True, supply=list(FOREIGN_LETTERS))
        self.assertEqual({w for m in moves for w in m.words_formed}, {"of"})
        moves = find_all_moves(board, list("o_"), words, True, supply=list(FOREIGN_LETTERS))
        self.assertIn("žof", {w for m in moves for w in m.words_formed})

    def test_it_does_not_count_a_supply_tile_for_the_whole_rack(self):
        words = OnlyWords("šokolaa", "okolaad")
        board = [[None] * 15 for _ in range(15)]
        move = select_move(board, list("okolaa"), words, True, "strong", supply=["š"])
        self.assertEqual(move.words_formed, ["šokolaa"])
        self.assertEqual(move.raw_score, (16 + 10) * 2)  # the Š on a double letter; without 50

    def test_it_prefers_the_word_whose_case_brings_points(self):
        words = OnlyWords("majas", "majag")
        board = [[None] * 15 for _ in range(15)]
        rack = list("majasg")

        def claim_points(formed):
            return max((o.points for o in offers_for(formed, {}, CASES)), default=0)

        self.assertEqual(select_move(board, rack, words, True, "strong").words_formed, ["majag"])
        move = select_move(board, rack, words, True, "strong", claim_points=claim_points)
        self.assertEqual(move.words_formed, ["majas"])

    def test_the_easy_one_does_not_shun_the_words_that_bring_points(self):
        """It picks from the middle of the scores, and a claim must not lift a word out of there."""
        words = OnlyWords("majaga", "ma", "aa", "ja", "jaga")
        board = [[None] * 15 for _ in range(15)]

        def picks(claim_points):
            random.seed(3)
            return [
                select_move(
                    board, list("majagaa"), words, True, "easy", claim_points=claim_points
                ).words_formed
                for _ in range(40)
            ]

        plain = picks(None)
        favourite = plain[0]
        self.assertEqual(picks(lambda formed: 100 if formed == favourite else 0), plain)

    def test_a_whole_game_keeps_every_tile(self):
        rng = random.Random(7)
        words = OnlyWords(
            "ma",
            "maja",
            "majas",
            "majaga",
            "saba",
            "of",
            "šefi",
            "aa",
            "as",
            "sa",
            "ka",
            "ja",
            "ta",
        )
        game = GameState(wordlist=words, form_index=CASES)
        for _ in range(60):
            if game.game_over:
                break
            moves = find_all_moves(
                game.board, game.current_player.rack, words, game.first_move, supply=game.supply
            )
            if not moves:
                game.next_player()
                continue
            game.lay_move(rng.choice(moves))
            game.validate_current_placement()
            offers = game.form_offers()
            self.assertTrue(game.commit_turn(claim=offers[0].field if offers else None))
            self.assertEqual(all_tiles(game), FULL_SET)


if __name__ == "__main__":
    unittest.main()
