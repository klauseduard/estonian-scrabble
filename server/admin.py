"""The page for the person who runs the server: the games, the players, and the missing words.

It names players, so it opens only with a password, and it is off when none is
set. Where the players connect from is not shown, and neither is anything that
would open their seats.
"""

import logging
import os
import secrets
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from .results import Results
from .room import Room, RoomManager
from .word_log import WordLog, report

PASSWORD_ENV = "SCRABBLE_ADMIN_PASSWORD"
_PAGE = Path(__file__).with_name("admin.html")
logger = logging.getLogger(__name__)
_basic = HTTPBasic(auto_error=False)
# Nobody reads more at once, and the best candidates come first
MAX_WORDS = 300
MAX_RESULTS = 200


def check_password(credentials: Optional[HTTPBasicCredentials] = Depends(_basic)):
    """Let the request pass only with the password; the browser asks for it by itself."""
    password = os.environ.get(PASSWORD_ENV)
    if not password:
        raise HTTPException(404, f"This page is off. Set {PASSWORD_ENV} to turn it on.")
    given = credentials.password if credentials else ""
    if not secrets.compare_digest(given.encode(), password.encode()):
        if credentials:  # the first request of a browser has none
            logger.warning("Somebody gave a wrong password for /admin")
        headers = {"WWW-Authenticate": 'Basic realm="admin", charset="UTF-8"'}
        raise HTTPException(401, headers=headers)


def describe_room(room: Room, now: float) -> Dict[str, Any]:
    """What the page tells about a room; all times are seconds before *now*."""

    def ago(moment: Optional[float]) -> Optional[int]:
        return None if moment is None else max(0, int(now - moment))

    if room.is_finished:
        state = "over"
    elif room.empty_since is not None:
        state = "left"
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


def describe_words(word_log: WordLog, known: Callable[[str], bool]) -> Dict[str, Any]:
    """The words that players missed, and those of the computer that they doubted."""
    found = report(word_log.read(), known)
    return {
        "collecting": word_log.path is not None,
        "total": len(found.wanted),
        "wanted": [asdict(word) for word in found.wanted[:MAX_WORDS]],
        "settled": found.settled[:MAX_WORDS],
        "disputed": [asdict(word) for word in found.disputed[:MAX_WORDS]],
    }


def create_router(
    room_manager: RoomManager, word_log: WordLog, results: Results, known: Callable[[str], bool]
) -> APIRouter:
    """The routes of the page; *known* tells whether the word list holds a word."""
    router = APIRouter()
    # At each route and not at the router, so that a test can see that none lacks it
    locked = [Depends(check_password)]

    @router.get("/admin", dependencies=locked)
    async def admin_page():
        return FileResponse(_PAGE, media_type="text/html")

    @router.get("/admin/page.js", dependencies=locked)
    async def admin_script():
        return FileResponse(_PAGE.with_suffix(".js"), media_type="text/javascript")

    @router.get("/admin/page.css", dependencies=locked)
    async def admin_style():
        return FileResponse(_PAGE.with_suffix(".css"), media_type="text/css")

    @router.get("/admin/games", dependencies=locked)
    async def admin_games():
        now = time.time()
        return {"games": [describe_room(room, now) for room in room_manager.rooms.values()]}

    @router.get("/admin/words", dependencies=locked)
    def admin_words():  # not async: the file may be long, and the games must go on
        return describe_words(word_log, known)

    @router.get("/admin/results", dependencies=locked)
    async def admin_results():
        return {"keeping": results.is_on, "results": results.everything()[:MAX_RESULTS]}

    # DELETE and not POST: another page can send a form here with the password that the
    # browser remembers, but not this method
    @router.delete("/admin/results/{result_id}", dependencies=locked)
    async def remove_result(result_id: str):
        if not results.remove(result_id):
            raise HTTPException(404)
        return {"removed": result_id}

    return router
