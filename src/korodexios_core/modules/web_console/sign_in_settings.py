"""What the sign-in routes read from the config: the allowed ways in and the proxy facts.

``core.ui.sign_in`` lists the ways a browser may sign in (``password``, ``link``, ``token``);
``core.ipc.trusted_proxies`` and ``core.ui.public_url`` say who stands in front of the daemon.
An invalid proxy value is logged once and read as empty, never a crash and never a 500.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from typing import Any, Final

from ...config.layered import LayeredConfig
from ...kernel.client_origin import clean_public_url, clean_trusted_proxies

METHODS: Final[tuple[str, ...]] = ("password", "link", "token")
_reported: set[str] = set()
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


def _report(problem: str) -> None:
    with _lock:
        if problem in _reported:
            return
        _reported.add(problem)
    logging.getLogger("korodexios.sign_in").warning("%s; read as empty", problem)


def _list(value: Any) -> list[Any]:
    return list(value) if isinstance(value, list | tuple) else []


def sign_in_settings(config: LayeredConfig) -> SignInSettings:
    """Return the sign-in settings; an unusable proxy value is reported and read as empty."""
    raw = config.get("core.ui.sign_in", list(METHODS))
    methods = tuple(m for m in METHODS if m in [str(x).strip().lower() for x in _list(raw)])
    trusted: tuple[str, ...] = ()
    public_url = ""
    try:
        trusted = clean_trusted_proxies(_list(config.get("core.ipc.trusted_proxies", [])))
    except ValueError as exc:
        _report(str(exc))
    try:
        public_url = clean_public_url(config.get_str("core.ui.public_url", ""))
    except ValueError as exc:
        _report(str(exc))
    return SignInSettings(methods, trusted, public_url)


def allows(config: LayeredConfig, method: str) -> bool:
    """True when *method* is listed in ``core.ui.sign_in``."""
    return method in sign_in_settings(config).methods
