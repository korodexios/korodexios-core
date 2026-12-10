"""Demo module "tickets": invented counts per state, for the shell's bubbles."""

from __future__ import annotations

from typing import Any

from korodexios_core.kernel.contract import Module
from korodexios_core.kernel.ipc import IpcRoute

COUNTS = {"waiting": 3, "error": 1, "done": 9}
OPEN = {"waiting": 3, "error": 1, "running": 2, "warning": 120}
ARCHIVE = {"done": 9, "ok": 4}
# invented rows in a mixed order; "opened" is epoch seconds, one is not a time at all
QUEUE = {
    "tickets": [
        {"title": "Printer jams", "state": "closed", "opened": 1764547200},
        {"title": "Login loop", "state": "failed", "opened": 1764979200},
        {"title": "Refund asked", "state": "pending", "opened": 1764374400},
        {"title": "New desk", "state": "pending", "opened": 1763596800},
        {"title": "Backup slow", "state": "slow", "opened": 1764806400},
        {"title": "Report build", "state": "working", "opened": 1765152000},
        {"title": "Lost badge", "state": "resolved", "opened": 1763424000},
        {"title": "Odd one", "state": "pending", "opened": "not a time"},
        {"title": "Digits only", "state": "pending", "opened": "20261209"},
    ]
}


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
                ("/api/v1/tickets/queue", QUEUE),
            )
        )


MODULE = TicketsModule()
