"""Demo module "tickets": invented counts per state, for the shell's bubbles."""

from __future__ import annotations

from typing import Any

from korodexios_core.kernel.cli_contract import CliArgument, CliCommand, CliRequest, CliSurface
from korodexios_core.kernel.contract import Module
from korodexios_core.kernel.ipc import IpcRoute

COUNTS = {"waiting": 3, "error": 1, "done": 9}
OPEN = {"waiting": 3, "error": 1, "running": 2, "warning": 120}
ARCHIVE = {"done": 9, "ok": 4}
# an invented sha256-like digest: the shell folds it away by what it looks like, not by its name
DIGEST = "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"
# (title, state, opened): rows in a mixed order; "opened" is epoch seconds, one is not a time
_ROWS = (
    ("Printer jams", "closed", 1764547200),
    ("Login loop", "failed", 1764979200),
    ("Refund asked", "pending", 1764374400),
    ("New desk", "pending", 1763596800),
    ("Backup slow", "slow", 1764806400),
    ("Report build", "working", 1765152000),
    ("Lost badge", "resolved", 1763424000),
    ("Odd one", "pending", "not a time"),
    ("Digits only", "pending", "20261209"),
)
QUEUE = {
    "tickets": [
        {
            "id": f"t-{number}",
            "title": title,
            "state": state,
            "opened": opened,
            "owner": "ann",
            "token": f"demo-token-{number}",  # a secret-looking name: never pre-filled in a form
            "etag": f'W/"{number * 977:04x}"',
            "revision": number,
            "checksum": DIGEST,
        }
        for number, (title, state, opened) in enumerate(_ROWS, start=1)
    ]
}

# words of the project's own: "new" is mapped to waiting in any case, "parked" is named by nothing
INTAKE = {
    "tickets": [
        {"title": "Desk move", "state": "new"},
        {"title": "Chair swap", "state": "New"},
        {"title": "Lamp later", "state": "parked"},
    ]
}


def _ticket(request: Any) -> dict[str, Any]:
    wanted = request.query.get("id", [""])[0]
    return {"ticket": next((row for row in QUEUE["tickets"] if row["id"] == wanted), {})}


def _reply(request: CliRequest) -> int:
    return 0


class TicketsModule(Module):
    name = "tickets"
    description = "Demo area: counts per state for the bubbles in the shell."
    version = "0.1.0"

    def register_cli(self, surface: CliSurface) -> None:
        surface.add_command(
            CliCommand(
                name="tickets",
                help="Demo tickets.",
                module_name=self.name,
                subcommands=(
                    CliCommand(
                        name="reply",
                        help="Answer one ticket.",
                        module_name=self.name,
                        handler=_reply,
                        args=(
                            CliArgument(("--ticket",), dest="ticket", help="Which ticket."),
                            CliArgument(("--etag",), dest="etag", help="Version answered."),
                            CliArgument(("--token",), dest="token", help="Access token."),
                            CliArgument(("--note",), dest="note", help="What to tell them."),
                        ),
                    ),
                ),
            )
        )

    def ipc_routes(self) -> tuple[Any, ...]:
        fixed = tuple(
            IpcRoute(path=path, handler=lambda request, body=body: dict(body), module=self.name)
            for path, body in (
                ("/api/v1/tickets/counts", COUNTS),
                ("/api/v1/tickets/open/counts", OPEN),
                ("/api/v1/tickets/archive/counts", ARCHIVE),
                ("/api/v1/tickets/queue", QUEUE),
                ("/api/v1/tickets/intake", INTAKE),
            )
        )
        return (*fixed, IpcRoute(path="/api/v1/tickets/ticket", handler=_ticket, module=self.name))


MODULE = TicketsModule()
