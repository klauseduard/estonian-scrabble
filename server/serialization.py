"""Serialize GameState to JSON-safe dictionaries for WebSocket transport."""

import dataclasses
from typing import Any, Dict, List, Optional

from game.form_card import Offer
from game.state import GameState


def serialize_board(game: GameState) -> List[List[Optional[str]]]:
    """Return the full 15x15 board as a 2D list of letters (None for empty)."""
    return [[cell for cell in row] for row in game.board]


def serialize_current_turn_tiles(game: GameState) -> List[Dict[str, int]]:
    """Return the positions of tiles placed during the current turn."""
    return [{"row": row, "col": col} for row, col in game.current_turn_tiles]


def serialize_score_preview(game: GameState) -> List[Dict[str, Any]]:
    """Return the score breakdown for the current placement."""
    breakdown = game.calculate_turn_score()
    return [{"word": word, "score": score} for word, score in breakdown]


def serialize_players(game: GameState) -> List[Dict[str, Any]]:
    """Return public player info (name, score) for all players."""
    return [{"name": player.name, "score": player.score} for player in game.players]


def serialize_form_card(game: GameState) -> Dict[str, Dict[str, Any]]:
    """Return who has claimed which field, and with which word."""
    return {
        field: {"player": claim.player, "word": claim.word.upper()}
        for field, claim in game.form_card.items()
    }


def serialize_offer(game: GameState, offer: Offer) -> Dict[str, Any]:
    """Return a field that can be claimed, or that was claimed with a move.

    When the form can belong to several words, *lemmas* names those that fit
    this field: the adessive "väil" is one of *väi*, and not of *väil*.
    """
    lemmas = game.form_index.lemmas_in_field(offer.word, offer.field)
    return {**dataclasses.asdict(offer), "word": offer.word.upper(), "lemmas": lemmas}


def serialize_game_state(
    game: GameState,
    player_index: int,
    last_move: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Build the full game-state payload for a specific player.

    Only the requesting player's rack is included (hidden information).
    """
    data: Dict[str, Any] = {
        "type": "game_state",
        "board": serialize_board(game),
        "players": serialize_players(game),
        "current_player_index": game.current_player_idx,
        "tiles_remaining": game.letters_in_bag,
        "game_over": game.game_over,
        "pass_ends_game": game.pass_ends_game,
        "kind": game.kind,
        "form_game": game.kind == "forms",  # for pages from before Doomino
        "supply": list(game.supply),
        "form_card": serialize_form_card(game),
        "laid_pairs": [pair._asdict() for pair in game.laid_pairs],
        "current_pairs": [],
        "blanks": [{"row": row, "col": col} for row, col in sorted(game.blank_designations)],
    }

    if last_move is not None:
        data["last_move"] = last_move

    # Only send the player's own rack
    if 0 <= player_index < len(game.players):
        data["rack"] = list(game.players[player_index].rack)
    else:
        data["rack"] = []

    # Active player sees their placed tiles and score preview
    if player_index == game.current_player_idx:
        data["current_turn_tiles"] = serialize_current_turn_tiles(game)
        data["score_preview"] = serialize_score_preview(game)
        data["turn_bonus"] = game.turn_bonus
        data["form_offers"] = [serialize_offer(game, offer) for offer in game.form_offers()]
        data["current_pairs"] = [pair._asdict() for pair in game.current_pairs]
    else:
        data["current_turn_tiles"] = []
        data["score_preview"] = []
        data["turn_bonus"] = 0
        data["form_offers"] = []

    return data


def serialize_game_over(
    game: GameState, time_penalties: Optional[List[int]] = None
) -> Dict[str, Any]:
    """Build the game-over payload with final scores and end-game breakdown.

    *time_penalties* is an optional per-player-index list of chess-clock
    overtime penalties (positive numbers of points to subtract, issue #39).
    """
    details = getattr(game, "end_game_details", None)
    if details:
        scores = [
            {
                "name": d["name"],
                "word_score": d["word_score"],
                "tile_deduction": d.get("tile_deduction", 0),
                "tile_bonus": d.get("tile_bonus", 0),
                "final_score": d["final_score"],
            }
            for d in details
        ]
    else:
        scores = [
            {
                "name": player.name,
                "word_score": player.score,
                "tile_deduction": 0,
                "tile_bonus": 0,
                "final_score": player.score,
            }
            for player in game.players
        ]

    # end_game_details preserves player order, so index alignment holds
    for i, entry in enumerate(scores):
        if game.form_index is not None:
            entry["card_points"] = game.players[i].card_points  # a part of the word_score
        penalty = time_penalties[i] if time_penalties and i < len(time_penalties) else 0
        entry["time_penalty"] = -penalty
        entry["final_score"] -= penalty

    return {
        "type": "game_over",
        "scores": scores,
    }
