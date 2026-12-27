"""How much one visitor can take from the server, so that enough is left for the others.

Nobody logs in, so a limit can count only connections and the addresses that
they come from. No limit concerns a person who plays: a whole school class
behind one address fits, and nobody sends so many messages by hand.
"""

import ipaddress
from typing import Optional

CONNECTIONS_PER_ADDRESS = 60  # two school classes
ROOMS_PER_ADDRESS = 60
PUBLIC_PER_ADDRESS = 10  # games in the list that all visitors see
ROOMS = 500  # with a game in each, about 180 MB of memory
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
    """Slows down whoever sends more than the limit, without a word about it.

    Each message uses a share of time. The shares can be used ahead for a
    burst, and grow back while nothing comes.
    """

    def __init__(self, now: float):
        self._used_until = now - BURST / MESSAGES_PER_SECOND

    def wait(self, now: float) -> float:
        """Count one message; return for how many seconds it has to wait."""
        earliest = now - BURST / MESSAGES_PER_SECOND
        self._used_until = max(self._used_until, earliest) + 1 / MESSAGES_PER_SECOND
        return max(0.0, self._used_until - now)
