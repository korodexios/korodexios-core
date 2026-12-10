"""A table's per-row action as the manifest carries it, including one that asks for a secret.

An action may say ``secret = "password"``: the shell then asks for a masked value before it
runs the command and sends it as that named argument in the request body, never inside the
argument list. It is not echoed, not kept in the shell's history or preferences, and not part
of the command line shown in the run card.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

_SECRET = re.compile(r"^[a-z][a-z0-9_]{0,31}$")


def row_action(
    item: Mapping[str, Any], command: str, args: dict[str, Any], build: Any, ident: str
) -> dict[str, Any] | None:
    """Return the manifest view of one row action, or None (with an issue) when it is unusable."""
    action_id = str(item.get("id"))
    action: dict[str, Any] = {
        "id": action_id,
        "label": build.say(item.get("label") or action_id),
        "command": command,
        "args": args,
        "confirm": bool(item.get("confirm", False)),
        "danger": bool(item.get("danger", False)),
    }
    secret = item.get("secret")
    if secret is None:
        return action
    if not isinstance(secret, str) or not _SECRET.match(secret):
        build.issue(
            f"row action {action_id!r}: secret must name an argument like 'password'", ident
        )
        return None
    action["secret"] = secret
    return action
