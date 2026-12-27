"""How much one visitor can take from the server, so that enough is left for the others.

Nobody logs in, so a limit can count only connections and the addresses that
they come from. No limit concerns a person who plays: a whole school class
behind one address fits, and nobody sends so many messages by hand.
"""

import ipaddress
from typing import Dict, Optional

CONNECTIONS_PER_ADDRESS = 60  # two school classes
ROOMS_PER_ADDRESS = 60
PUBLIC_PER_ADDRESS = 10  # games in the list that all visitors see
ROOMS = 500  # with a game in each, about 180 MB of memory
WRONG_CODES_PER_MINUTE = 20  # at this pace, all codes of rooms take two weeks
MESSAGES_PER_SECOND = 20
BURST = 60  # so many may come at once after a rest
MAX_BODY = 4096  # bytes of a request; messages of a connection: see the Dockerfile


def address_of(host: Optional[str]) -> Optional[str]:
    """What counts as one address, or None when it is not known who is behind it.

    A customer can get a whole network of IPv6 addresses, up to a /48. A
    private address belongs to this computer, to the same network, or to a web
    server in front that did not tell whom it serves; there a limit would count
    all visitors together.
    """
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return None
    if not address.is_global:
        return None
    if address.version == 6:
        return str(ipaddress.ip_network((address, 48), strict=False))
    return str(address)


class Pace:
    """Tells when something comes more often than *per_second*, apart from a *burst*.

    Each event uses a share of time. The shares can be used ahead for a burst,
    and grow back while nothing comes.
    """

    def __init__(self, now: float, per_second: float = MESSAGES_PER_SECOND, burst: int = BURST):
        self._share = 1 / per_second
        self._reserve = burst / per_second
        self._used_until = now - self._reserve

    def wait(self, now: float) -> float:
        """Count one event; return for how many seconds it has to wait."""
        self._used_until = max(self._used_until, now - self._reserve) + self._share
        return max(0.0, self._used_until - now)

    def is_used_up(self, now: float) -> bool:
        return self._used_until >= now

    def has_rested(self, now: float) -> bool:
        return self._used_until <= now - self._reserve


class Guesses:
    """Counts the wrong room codes of each address, so that no script finds the games of others."""

    def __init__(self):
        self._paces: Dict[str, Pace] = {}

    def __len__(self) -> int:
        return len(self._paces)

    def are_used_up(self, address: Optional[str], now: float) -> bool:
        return address in self._paces and self._paces[address].is_used_up(now)

    def count(self, address: Optional[str], now: float):
        """Remember a wrong code. Nothing is counted for an address that is not known."""
        if address is None:
            return
        if len(self._paces) >= 1000:
            self._paces = {a: pace for a, pace in self._paces.items() if not pace.has_rested(now)}
        if address not in self._paces:
            per_second = WRONG_CODES_PER_MINUTE / 60
            # After a restart of the server, each open page asks once for a room that is gone
            self._paces[address] = Pace(now, per_second, burst=CONNECTIONS_PER_ADDRESS)
        self._paces[address].wait(now)
