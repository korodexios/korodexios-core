"""Demo module "tickets": invented counts per state, for the shell's bubbles."""

from __future__ import annotations

from typing import Any

from korodexios_core.kernel.contract import Module
from korodexios_core.kernel.ipc import IpcRoute

COUNTS = {"waiting": 3, "error": 1, "done": 9}
OPEN = {"waiting": 3, "error": 1, "running": 2, "warning": 120}
ARCHIVE = {"done": 9, "ok": 4}


class TicketsModule(Module):
    name = "tickets"
    description = "Demo area: counts per state for the bubbles in the shell."
    version = "0.1.0"

    def ipc_routes(self) -> tuple[Any, ...]:
        return tuple(
            IpcRoute(path=path, handler=lambda request, body=body: dict(body), module=self.name)
            for path, body in (
                ("/api/v1/tickets/counts", COUNTS),
                ("/api/v1/tickets/open/counts", OPEN),
                ("/api/v1/tickets/archive/counts", ARCHIVE),
            )
        )


MODULE = TicketsModule()
