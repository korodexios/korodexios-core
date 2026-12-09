"""Calling a module's optional hooks, and its diagnostics only when someone reads them."""

from __future__ import annotations

import threading
from dataclasses import replace
from typing import Any

from ..exceptions import ModuleContractError
from .diagnostics import DiagnosticCheck


def call_hook(module: Any, name: str, logger: Any) -> Any:
    """Call an optional module hook, isolating a broken one from the boot.

    The chassis collects the declarative hooks when a module registers, which is before
    `init(context)` has run: a module that reads its configuration, paths, or logger in
    `ipc_routes()` or `diagnostics()` therefore raises `ModuleContractError` on the first
    pass. That is not a boot failure - the hooks are collected again once `init()` ran - so
    the expected case is logged at debug level and the module keeps its baseline report.
    """
    hook = getattr(module, name, None)
    if not callable(hook):
        return None
    try:
        return hook()
    except ModuleContractError as exc:
        logger.debug(
            f"module hook {name} ran before init(context): {exc}",
            module=getattr(module, "name", "?"),
        )
        return None
    except Exception as exc:
        logger.error(
            f"module hook {name} failed: {type(exc).__name__}: {exc}",
            module=getattr(module, "name", "?"),
        )
        return None


def collect_diagnostics(module: Any, name: str, logger: Any) -> tuple[DiagnosticCheck, ...]:
    """Return the diagnostic checks a module contributes to 'kdx doctor'.

    A module queried before `init(context)` that raised `ModuleContractError` contributes no
    checks on that pass; the chassis asks again after `init()` ran.
    """
    declared = call_hook(module, "diagnostics", logger)
    if declared is None:
        return ()
    if isinstance(declared, DiagnosticCheck):
        declared = (declared,)
    checks: list[DiagnosticCheck] = []
    for candidate in declared:
        if isinstance(candidate, DiagnosticCheck):
            checks.append(candidate if candidate.module else replace(candidate, module=name))
        else:
            logger.error(
                f"module {name} reported {candidate!r}, which is not a diagnostic check",
                module=name,
            )
    return tuple(checks)


class _Unlogged:
    """The logger of a record built outside a registry: it keeps nothing."""

    def debug(self, message: str, **fields: Any) -> None:
        """Drop a debug line."""

    def error(self, message: str, **fields: Any) -> None:
        """Drop an error line."""


class CheckCache:
    """One module's diagnostic checks, collected the first time someone reads them.

    A module's checks may read files, a database or the network, and most commands never
    show them, so the chassis does not run them while it loads: the first reader pays
    ('kdx doctor', 'kdx status', 'kdx modules', the status route, MCP kdx_health), once per
    process. `forget()` makes the next reader collect them again.
    """

    def __init__(self, logger: Any = None) -> None:
        self._logger = logger if logger is not None else _Unlogged()
        self._lock = threading.Lock()
        self._checks: tuple[DiagnosticCheck, ...] | None = None

    def read(self, module: Any, name: str) -> tuple[DiagnosticCheck, ...]:
        """Return the checks of *module*, running its `diagnostics()` hook on first read."""
        with self._lock:
            if self._checks is None:
                self._checks = collect_diagnostics(module, name, self._logger)
            return self._checks

    def forget(self) -> None:
        """Drop the collected checks; the next `read()` runs the hook again."""
        with self._lock:
            self._checks = None
