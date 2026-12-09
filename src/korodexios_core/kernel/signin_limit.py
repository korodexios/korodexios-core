"""Slow down password guessing per user name and per client address.

The first FREE_TRIES failures of a key cost nothing; each further failure makes the key
wait min(30 * 2**k, 900) seconds, k being the failures past the free ones minus one.
Success clears the name's record, never the address's: one address cannot reset its
own count by signing in to an account it owns.
"""

from __future__ import annotations

import math
import threading
import time
from collections import OrderedDict
from collections.abc import Callable

FREE_TRIES = 5
BASE_WAIT = 30
MAX_WAIT = 900
QUIET_RESET = 3600
"""Seconds without a failure after which a key starts again from zero."""
_TRACKED = 4096
_EXPONENT_CAP = 5  # 30 * 2**5 already exceeds MAX_WAIT


class SignInLimiter:
    """Thread-safe failure counter with exponential waits, at most 4096 keys."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        # key -> (failures, blocked until, last failure); "n:" keys are names, "a:" addresses.
        self._table: OrderedDict[str, tuple[int, float, float]] = OrderedDict()

    def wait(self, name: str, address: str) -> int:
        """Return the seconds still to wait before a password is tried (0: go on)."""
        now = self._clock()
        with self._lock:
            until = max(
                (self._table.get(key, (0, 0.0, 0.0))[1] for key in self._keys(name, address)),
                default=0.0,
            )
        return max(0, math.ceil(until - now))

    def failed(self, name: str, address: str) -> None:
        """Count a wrong password against *name* and *address*."""
        now = self._clock()
        with self._lock:
            for key in self._keys(name, address):
                old, _, last = self._table.pop(key, (0, 0.0, 0.0))
                count = (old if now - last <= QUIET_RESET else 0) + 1
                until = 0.0
                if count > FREE_TRIES:
                    exponent = min(count - FREE_TRIES - 1, _EXPONENT_CAP)
                    until = now + min(BASE_WAIT * 2**exponent, MAX_WAIT)
                self._table[key] = (count, until, now)
                while len(self._table) > _TRACKED:
                    self._table.popitem(last=False)  # the oldest key makes room

    def succeeded(self, name: str, address: str) -> None:
        """Forget the failures of *name*; the failures of *address* stay."""
        # Deliberate: the address key stays, so signing in to an own account resets nothing.
        with self._lock:
            self._table.pop(f"n:{name}", None)

    def tracked(self) -> int:
        """Return how many keys are remembered."""
        with self._lock:
            return len(self._table)

    @staticmethod
    def _keys(name: str, address: str) -> tuple[str, str]:
        return f"n:{name}", f"a:{address}"
