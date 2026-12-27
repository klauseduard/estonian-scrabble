"""Carries the games over a restart of the server.

A server that stops writes its rooms to a file, and the next one reads the file
and deletes it. The pages of the players connect again by themselves, so a new
version costs them a few seconds. A crash writes nothing, and its games are lost.

The file holds what the game needs: the names, the moves, the tiles, and what
opens the seats. It holds no address of a player and no chat, and only the user
of the server can read it.
"""

import json
import logging
import os
from collections.abc import Callable, Iterable
from typing import Any, List, Optional

from game.ai_player import Move
from game.domino import Pair
from game.form_card import Claim
from game.state import GameState, Player

from .room import OpenMove, Room

logger = logging.getLogger(__name__)

PATH_ENV = "SCRABBLE_GAMES"

# Raise it when a value gets another meaning. A new or a missing name is
# noticed without that: such a game is dropped, because a wrong board would be
# worse than none.
FORMAT = 1

_CLASSES = {cls.__name__: cls for cls in (Claim, Move, OpenMove, Pair, Player)}


def write(path: Optional[str], rooms: Iterable[Room]) -> None:
    """Write the rooms down. One that cannot be written does not cost the others."""
    if path is None:
        return
    saved = []
    for room in rooms:
        try:
            game = room.game and _pack(room.game.snapshot())
            saved.append({"room": _pack(room.snapshot()), "game": game})
        except TypeError as e:
            logger.warning("A game could not be saved: %s", e)
    if not saved:
        return
    text = json.dumps({"format": FORMAT, "rooms": saved}, ensure_ascii=False)
    part = f"{path}.part"
    try:
        descriptor = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with open(descriptor, "w", encoding="utf-8") as file:
            file.write(text)
        os.replace(part, path)
    except OSError as e:
        logger.warning("The games could not be saved: %s", e)


def read(path: Optional[str], new_game: Callable[[Room], GameState]) -> List[Room]:
    """Return the rooms of the file, and delete it: a second start must not repeat them.

    *new_game* makes a game for a room, with the word list and without moves.
    """
    if path is None or not os.path.exists(path):
        return []
    try:
        try:
            with open(path, encoding="utf-8") as file:
                text = file.read()
        finally:
            os.remove(path)
        data = json.loads(text)
        if data["format"] != FORMAT:
            raise ValueError(f"the file has the format {data['format']}, not {FORMAT}")
        saved = list(data["rooms"])
    except (OSError, ValueError, KeyError, TypeError) as e:
        logger.warning("The saved games could not be read: %r", e)
        return []

    rooms = []
    for entry in saved:
        try:
            rooms.append(_room_of(entry, new_game))
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            logger.warning("A saved game was dropped: %r", e)
    return rooms


def _room_of(entry: Any, new_game: Callable[[Room], GameState]) -> Room:
    state = _unpack(entry["room"])
    room = Room(state["code"])
    room.restore(state)
    if entry["game"] is not None:
        room.game = new_game(room)
        moves = _unpack(entry["game"])
        if moves.keys() != room.game.snapshot().keys():
            raise ValueError("the game has other fields in this version")
        room.game.restore(moves)
    return room


# JSON knows neither sets nor tuples nor our own classes. Each of them becomes
# {"%": its name, "of": its parts}. Only the classes named above come back, so
# the file cannot make the server run anything.


def _pack(value: Any) -> Any:
    kind = type(value)
    if value is None or kind in (bool, int, float, str):
        return value
    if kind is list:
        return [_pack(item) for item in value]
    if kind in (set, tuple):
        return {"%": kind.__name__, "of": [_pack(item) for item in value]}
    if kind is dict:
        if all(type(key) is str for key in value) and "%" not in value:
            return {key: _pack(item) for key, item in value.items()}
        return {"%": "dict", "of": [[_pack(key), _pack(item)] for key, item in value.items()]}
    if kind in _CLASSES.values():
        fields = value._asdict() if isinstance(value, tuple) else vars(value)
        return {"%": kind.__name__, "of": {key: _pack(item) for key, item in fields.items()}}
    raise TypeError(f"no way to write a {kind.__name__}")


def _unpack(value: Any) -> Any:
    if isinstance(value, list):
        return [_unpack(item) for item in value]
    if not isinstance(value, dict):
        return value
    if "%" not in value:
        return {key: _unpack(item) for key, item in value.items()}
    kind, parts = value["%"], value["of"]
    if kind == "set":
        return {_unpack(item) for item in parts}
    if kind == "tuple":
        return tuple(_unpack(item) for item in parts)
    if kind == "dict":
        return {_unpack(key): _unpack(item) for key, item in parts}
    return _CLASSES[kind](**{key: _unpack(item) for key, item in parts.items()})
