"""``core.ui.show_fields``: technical fields an admin chose to show to everyone.

Each entry is ``area/panel:field`` (for example ``tickets/queue:id``). The settings editor and
``kdx config set`` refuse anything else, and the manifest only carries entries that pass, so a
hand-edited file cannot put junk or an unbounded list in front of the browser.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

SHOW_FIELDS_KEY = "core.ui.show_fields"
MAX_SHOW_FIELDS = 200
MAX_SHOW_FIELD_LENGTH = 160
_ENTRY = re.compile(r"^[A-Za-z0-9_.\-]{1,64}/[A-Za-z0-9_.\-]{1,64}:[A-Za-z0-9_.\-]{1,64}$")


def show_field_problem(entry: Any) -> str:
    """Return what is wrong with one entry, or '' when it is ``area/panel:field``."""
    text = str(entry)
    if not isinstance(entry, str) or len(text) > MAX_SHOW_FIELD_LENGTH or not _ENTRY.match(text):
        return f"{text[:60]!r} is not 'area/panel:field', like tickets/queue:id"
    return ""


def show_fields_problem(value: Any) -> str:
    """Return what is wrong with a whole ``core.ui.show_fields`` value, or ''."""
    if not isinstance(value, list | tuple):
        return f"{SHOW_FIELDS_KEY} must be a list of 'area/panel:field' entries"
    if len(value) > MAX_SHOW_FIELDS:
        return f"{SHOW_FIELDS_KEY} holds {len(value)} entries; the limit is {MAX_SHOW_FIELDS}"
    for entry in value:
        problem = show_field_problem(entry)
        if problem:
            return f"{SHOW_FIELDS_KEY}: {problem}"
    return ""


def clean_show_fields(raw: Any) -> list[str]:
    """Return the valid, unique entries of a stored value (anything else is dropped)."""
    items: Iterable[Any] = raw if isinstance(raw, list | tuple) else ()
    found: list[str] = []
    for entry in items:
        if not show_field_problem(entry) and entry not in found:
            found.append(entry)
        if len(found) >= MAX_SHOW_FIELDS:
            break
    return found
