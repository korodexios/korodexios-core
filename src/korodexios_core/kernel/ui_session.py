"""The web console's session cookie: a signed, expiring stand-in for a token.

Browsers do not keep cookies apart by port, so a cookie set by the daemon on ``localhost``
travels to every other server on that host - another project's daemon, a dev server, any
local tool. The cookie therefore never holds the token itself. It holds who signed in, until
when, and an HMAC over both, keyed by a hash of the token that signed in:

    v1.<name>.<expires>.<nonce>.<hex signature>

The daemon checks the signature and the expiry itself (Max-Age is only the browser's side);
rotating a user's token, or a new shared token, ends every session it signed. The name carries
the port the browser dialled (``kdx_session_<port>``), so two daemons on one host keep their
sessions apart. Stdlib only; nothing here opens a socket.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
import urllib.parse
from collections.abc import Mapping
from typing import Any

from .users import OWNER_NAME, Caller, UserStore, hash_token

COOKIE_PREFIX = "kdx_session"
VERSION = "v1"
SESSION_SECONDS_DEFAULT = 12 * 3600
"""How long a session lives on the server when the browser keeps it only until it closes."""


def cookie_name(headers: Mapping[str, str] | Any) -> str:
    """Return the cookie name for the port in the request's 'Host' header."""
    host = str(headers.get("Host") or "").strip()
    if host.startswith("["):
        port = host.split("]:", 1)[1] if "]:" in host else ""
    else:
        port = host.rsplit(":", 1)[1] if host.count(":") == 1 else ""
    return f"{COOKIE_PREFIX}_{port}" if port.isdigit() else COOKIE_PREFIX


def presented(headers: Mapping[str, str] | Any) -> str:
    """Return the session value this daemon's cookie carries, or an empty string."""
    wanted = cookie_name(headers)
    for part in str(headers.get("Cookie") or "").split(";"):
        name, _, value = part.strip().partition("=")
        if name == wanted:
            value = urllib.parse.unquote(value.strip())
            # only a signed session counts: a raw token in a cookie (the 0.9.7 form) is not read
            return value if value.startswith(f"{VERSION}.") else ""
    return ""


def _signature(key: str, name: str, expires: int, nonce: str) -> str:
    message = f"{VERSION}.{name}.{expires}.{nonce}".encode()
    return hmac.new(key.encode("utf-8"), message, hashlib.sha256).hexdigest()


def mint(name: str, key: str, seconds: int) -> str:
    """Return a session value for *name*, signed with *key*, valid for *seconds*."""
    expires = int(time.time()) + max(60, int(seconds))
    nonce = secrets.token_hex(8)
    return f"{VERSION}.{name}.{expires}.{nonce}.{_signature(key, name, expires, nonce)}"


def signing_key(name: str, shared_token: str, users: UserStore | None) -> str:
    """Return the key that signs *name*'s sessions: a hash of the token that signed in."""
    if name == OWNER_NAME:
        return hash_token(shared_token) if shared_token else ""
    user = users.get(name) if users is not None else None
    return user.token_hash if user is not None else ""


def caller_for(value: str | None, shared_token: str, users: UserStore | None) -> Caller | None:
    """Return who a session value belongs to, or None when it is forged, altered or expired."""
    parts = str(value or "").split(".")
    if len(parts) != 5 or parts[0] != VERSION or not parts[2].isdigit():
        return None
    _, name, expires_text, nonce, signature = parts
    key = signing_key(name, shared_token, users)
    if not key or int(expires_text) < time.time():
        return None
    if not hmac.compare_digest(signature, _signature(key, name, int(expires_text), nonce)):
        return None
    if name == OWNER_NAME:
        return Caller(OWNER_NAME, "admin", "shared")
    user = users.get(name) if users is not None else None
    return Caller(user.name, user.role, "user") if user is not None else None


def cookie_line(name: str, value: str, max_age: int, *, secure: bool, clear: bool = False) -> str:
    """Return the Set-Cookie value: HttpOnly, SameSite=Lax, path-wide, Secure over TLS."""
    parts = [f"{name}={urllib.parse.quote(value, safe='')}", "Path=/", "HttpOnly", "SameSite=Lax"]
    if secure:
        parts.append("Secure")
    if clear:
        parts.append("Max-Age=0")
    elif max_age > 0:
        parts.append(f"Max-Age={max_age}")
    return "; ".join(parts)
