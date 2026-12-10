"""The one status vocabulary: six words every project uses so the console can count and colour them.

In severity order: ``error``, ``waiting``, ``warning``, ``running``, ``ok``, ``done``.
A chip column or a Home card maps its own words with
``states = { pending = "waiting", failed = "error" }``.
"""

from __future__ import annotations

import difflib
from collections.abc import Mapping
from typing import Any

STATES = ("error", "waiting", "warning", "running", "ok", "done")
SEVERITY: dict[str, int] = {state: rank for rank, state in enumerate(STATES)}
MAX_STATES = 32
# old key names a hint must still point away from
RENAMED = {"tones": "states", "tone": "state", "badge": "counts"}


def closest(word: str) -> str:
    """Return a clause naming the state nearest to *word*, or the list of all six."""
    near = difflib.get_close_matches(word, STATES, n=1)
    return f"did you mean {near[0]!r}?" if near else f"known states: {', '.join(STATES)}"


def states_map(raw: Any, build: Any, ident: str) -> dict[str, str]:
    """Return the ``{value: state}`` map of a chip column or card; an unknown state is reported."""
    if not isinstance(raw, Mapping):
        return {}
    found: dict[str, str] = {}
    for word, state in list(raw.items())[:MAX_STATES]:
        if str(state) in SEVERITY:
            found[str(word)] = str(state)
        else:
            build.issue(
                f"state {str(state)!r} for {str(word)!r} is not known; {closest(str(state))}", ident
            )
    return found
