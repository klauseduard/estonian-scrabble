"""The last move, as long as it can still be taken back."""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set


@dataclass
class OpenMove:
    """A move that the other players may still challenge or have to approve.

    A room has one from the commit until the next player acts, and otherwise
    none. So whoever may act next does not ask what is left over from the last
    move: Room.game_waits and Room.must_wait tell it. Players are seats, which
    stay the same during a game; names need not differ.
    """

    author: int
    before: Dict[str, Any]  # GameState.snapshot() with the tiles of the move on the board
    unknown_words: List[str] = field(default_factory=list)
    # Who has not yet approved a word that is not in the dictionary
    awaits: Set[int] = field(default_factory=set)
    challenger: Optional[int] = None  # whose challenge the author has not yet answered

    @property
    def unsettled(self) -> bool:
        """Whether somebody has to answer before the game goes on."""
        return bool(self.awaits) or self.challenger is not None
