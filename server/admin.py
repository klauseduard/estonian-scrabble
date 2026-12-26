"""The page for the person who runs the server: which games are on, who plays, and since when.

It names players, so it opens only with a password, and it is off when none is
set. Where the players connect from is not shown, and neither is anything that
would open their seats.
"""

import os
import secrets
import time
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from .room import Room, RoomManager

PASSWORD_ENV = "SCRABBLE_ADMIN_PASSWORD"
_PAGE = Path(__file__).with_name("admin.html")
_basic = HTTPBasic(auto_error=False)


def check_password(credentials: Optional[HTTPBasicCredentials] = Depends(_basic)):
    """Let the request pass only with the password; the browser asks for it by itself."""
    password = os.environ.get(PASSWORD_ENV)
    if not password:
        raise HTTPException(404, f"This page is off. Set {PASSWORD_ENV} to turn it on.")
    given = credentials.password if credentials else ""
    if not secrets.compare_digest(given.encode(), password.encode()):
        headers = {"WWW-Authenticate": 'Basic realm="Eesti Scrabble", charset="UTF-8"'}
        raise HTTPException(401, headers=headers)


def describe_room(room: Room, now: float) -> Dict[str, Any]:
    """What the page tells about a room; all times are seconds before *now*."""

    def ago(moment: Optional[float]) -> Optional[int]:
        return None if moment is None else max(0, int(now - moment))

    if room.empty_since is not None:
        state = "left"
    elif room.game is not None and room.game.game_over:
        state = "over"
    elif room.started:
        state = "playing"
    else:
        state = "waiting"
    return {
        "state": state,
        "started": room.started,
        "age": ago(room.started_at if room.started else room.created_at),
        "moves": len(room.move_history),
        "last_move": ago(room.last_move_at),
        "left": ago(room.empty_since),
        "players": [
            {
                "name": player["name"],
                "here": i in room.ai_players or player["ws"] is not None,
                "computer": i in room.ai_players,
            }
            for i, player in enumerate(room.players)
        ],
    }


def create_router(room_manager: RoomManager) -> APIRouter:
    router = APIRouter()
    # At each route and not at the router, so that a test can see that none lacks it
    locked = [Depends(check_password)]

    @router.get("/admin", dependencies=locked)
    async def admin_page():
        return FileResponse(_PAGE, media_type="text/html")

    @router.get("/admin/games", dependencies=locked)
    async def admin_games():
        now = time.time()
        return {"games": [describe_room(room, now) for room in room_manager.rooms.values()]}

    return router
