"""A table's per-row action as the manifest carries it, including one that asks for a secret.

An action may say ``secret = "password"``: the shell then asks for a masked value before it
runs the command and sends it as that named argument in the request body, never inside the
argument list. It is not echoed, not kept in the shell's history or preferences, and not part
of the command line shown in the run card.

An action may say ``form = true``: the shell then opens the command's form under the table
instead of running it. Each argument written as ``{column}`` is filled from the row and moved
under the form's "Technical details" (a secret is never filled from a row, and an argument
whose column the row lacks stays visible and empty); a person fills only what is left.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from ..config.layered import is_secret_key

_SECRET = re.compile(r"^[a-z][a-z0-9_]{0,31}$")


def secret_name_ok(name: str) -> bool:
    """True when *name* can carry a secret: an argument name the masking knows, not 'argv'."""
    return bool(_SECRET.match(name)) and name != "argv" and is_secret_key(name)


def field_problem(name: str, kind: str, kinds: tuple[str, ...]) -> str:
    """Return what is wrong with a form field of *kind* named *name*, or '' when it is fine."""
    if kind and kind not in kinds:
        return f"field {name!r}: kind {kind!r} is not one of {', '.join(kinds)}"
    if kind == "password" and not secret_name_ok(name):
        return f"field {name!r}: a password field needs a secret-looking name like 'password'"
    return ""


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
    if item.get("form") is not None:
        if not isinstance(item["form"], bool):
            build.issue(f"row action {action_id!r}: form must be true or false", ident)
        elif item["form"]:
            action["form"] = True
    secret = item.get("secret")
    if secret is None:
        return action
    if action.get("form"):
        build.issue(f"row action {action_id!r}: use form or secret, not both", ident)
        return None
    if not isinstance(secret, str) or not secret_name_ok(secret):
        build.issue(
            f"row action {action_id!r}: secret must name an argument like 'password' "
            "(a secret-looking name, not 'argv')",
            ident,
        )
        return None
    action["secret"] = secret
    return action
