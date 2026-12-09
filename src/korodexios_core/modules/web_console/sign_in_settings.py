"""What the sign-in routes read from the config: the allowed ways in and the proxy facts.

``core.ui.sign_in`` lists the ways a browser may sign in (``password``, ``link``, ``token``);
``core.ipc.trusted_proxies`` and ``core.ui.public_url`` say who stands in front of the daemon.
An invalid proxy value is logged once and read as empty, never a crash and never a 500.
"""

from __future__ import annotations

import threading
import weakref
from dataclasses import dataclass
from typing import Any, Final

from ...config.layered import LayeredConfig
from ...kernel.client_origin import clean_public_url, clean_trusted_proxies

METHODS: Final[tuple[str, ...]] = ("password", "link", "token")
_reported: weakref.WeakKeyDictionary[Any, dict[str, str]] = weakref.WeakKeyDictionary()
_lock = threading.Lock()


@dataclass(frozen=True, slots=True)
class SignInSettings:
    """The sign-in facts of one request."""

    methods: tuple[str, ...]
    trusted: tuple[str, ...]
    public_url: str

    @property
    def proxied(self) -> bool:
        """True when a proxy is declared: then no request counts as local."""
        return bool(self.public_url or self.trusted)


def _check(logs: Any, key: str, problem: str) -> None:
    """Log *problem* for config *key* once; it is reported again when the value changes."""
    with _lock:
        seen = _reported.setdefault(logs, {})
        if not problem:
            seen.pop(key, None)
        elif seen.get(key) != problem:
            seen[key] = problem
            logs.get("web_console.sign_in").warning(problem)


def _list(value: Any) -> list[Any] | None:
    return list(value) if isinstance(value, list | tuple) else None


def sign_in_settings(config: LayeredConfig, logs: Any) -> SignInSettings:
    """Return the sign-in settings; an unusable value is reported once and read as empty."""
    raw = _list(config.get("core.ui.sign_in", list(METHODS)))
    names = [str(x).strip().lower() for x in (METHODS if raw is None else raw)]
    bad = raw is None or any(name not in METHODS for name in names)
    _check(
        logs,
        "sign_in",
        f"core.ui.sign_in: {raw!r} is not a list of {METHODS}; unknown entries are ignored"
        if bad
        else "",
    )
    methods = tuple(m for m in METHODS if m in names)
    trusted: tuple[str, ...] = ()
    public_url = ""
    problem = ""
    try:
        trusted = clean_trusted_proxies(_list(config.get("core.ipc.trusted_proxies", [])) or [])
    except ValueError as exc:
        problem = str(exc)
    _check(logs, "trusted_proxies", problem)
    problem = ""
    try:
        public_url = clean_public_url(config.get_str("core.ui.public_url", ""))
    except ValueError as exc:
        problem = str(exc)
    _check(logs, "public_url", problem)
    return SignInSettings(methods, trusted, public_url)


def allows(context: Any, method: str) -> bool:
    """True when *method* is listed in ``core.ui.sign_in``."""
    return method in sign_in_settings(context.config, context.logs).methods
