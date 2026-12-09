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
        with self._lock:
            self._count(name, address, self._clock(), 1)

    def begin(self, name: str, address: str) -> int:
        """Start one attempt atomically: return the wait, or 0 after counting it as a failure.

        Counting before the password is checked lets no parallel burst slip past the wait;
        ``settle`` takes the count back when the attempt turns out right.
        """
        now = self._clock()
        with self._lock:
            until = max(
                (self._table.get(key, (0, 0.0, 0.0))[1] for key in self._keys(name, address)),
                default=0.0,
            )
            if until > now:
                return math.ceil(until - now)
            self._count(name, address, now, 1)
        return 0

    def settle(self, name: str, address: str, *, ok: bool) -> None:
        """End an attempt from ``begin``: a right password clears the name, frees the address."""
        if not ok:
            return
        with self._lock:
            self._table.pop(f"n:{name}", None)
            self._count(name, address, self._clock(), -1, only_address=True)

    def _count(
        self, name: str, address: str, now: float, step: int, *, only_address: bool = False
    ) -> None:
        for key in self._keys(name, address)[1 if only_address else 0 :]:
            old, until, last = self._table.pop(key, (0, 0.0, 0.0))
            count = max(0, (old if now - last <= QUIET_RESET else 0) + step)
            if step > 0:
                until = 0.0
                if count > FREE_TRIES:
                    exponent = min(count - FREE_TRIES - 1, _EXPONENT_CAP)
                    until = now + min(BASE_WAIT * 2**exponent, MAX_WAIT)
            elif count <= FREE_TRIES:
                until = 0.0
            if count:
                self._table[key] = (count, until, last if step < 0 else now)
            while len(self._table) > _TRACKED:
                self._table.popitem(last=False)  # the oldest key makes room

    def succeeded(self, name: str, address: str) -> None:
        """Forget the failures of *name*; the failures of *address* stay."""
        # Deliberate: the address key stays, so signing in to an own account resets nothing.
        with self._lock:
            self._table.pop(f"n:{name}", None)

    def clear(self) -> None:
        """Forget every failure (a new chassis starts clean)."""
        with self._lock:
            self._table.clear()

    def tracked(self) -> int:
        """Return how many keys are remembered."""
        with self._lock:
            return len(self._table)

    @staticmethod
    def _keys(name: str, address: str) -> tuple[str, str]:
        return f"n:{name}", f"a:{address}"
