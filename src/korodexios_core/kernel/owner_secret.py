"""The owner's lasting session secret: random bytes next to users.json, sealed like session.key.

The shared token may be new on every start (``token_source`` "ephemeral"), so it cannot key
the owner's sessions: a restart would sign the owner out. The sessions are keyed by this
secret instead; a *static* token still takes part, so changing it signs the owner out.
Deleting ``data/owner.key`` (then restarting) signs the owner out too.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
from pathlib import Path
from typing import Any

from . import session_keys
from .session_keys import SECRET_BYTES
from .users import UserStore, hash_token

OWNER_FILE = "owner.key"
_PROCESS_SECRET = secrets.token_bytes(SECRET_BYTES)
"""Used only without a user store: such sessions end with the process."""
_LOCK = threading.Lock()
_KNOWN: dict[str, tuple[tuple[int, int, int] | None, bytes]] = {}


def owner_secret(users: UserStore | None) -> bytes:
    """Return the owner's secret; make and keep it the first time."""
    if users is None:
        return _PROCESS_SECRET
    path = Path(users.path).with_name(OWNER_FILE)
    with _LOCK:
        stamp = session_keys._stamp(path)
        known = _KNOWN.get(str(path))
        if known is not None and known[0] == stamp:
            return known[1]
        secret: bytes | None = session_keys._IO["read"](path)
        if not secret or len(secret) < SECRET_BYTES:
            secret = secrets.token_bytes(SECRET_BYTES)
            try:
                session_keys._IO["write"](path, secret)
            except OSError:
                return secret  # unwritable: this process only
            secret = session_keys._IO["read"](path) or secret  # the file on disk wins a race
        _KNOWN[str(path)] = (session_keys._stamp(path), secret)
        return secret


def shared_base(server: Any) -> str:
    """Return what keys the owner's sessions: the secret, plus the token only when it is static."""
    users = getattr(server, "users", None)
    base = hmac.new(owner_secret(users), b"owner", hashlib.sha256).hexdigest()
    if str(getattr(server, "token_source", "")) == "static":
        token = str(getattr(server, "discovery_token", "") or "")
        return f"{base}:{hash_token(token)}"
    return base
