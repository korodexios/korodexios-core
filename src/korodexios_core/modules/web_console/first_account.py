"""The first account, made in the browser while nobody can administer yet.

While no admin exists, ``POST /api/v1/ui/setup`` creates one from ``{name, password, code}``.
A request from the daemon's own machine needs no code; any other needs the 6-digit code the
daemon prints at start (``kdx ui setup-code`` prints it again). The code lives in memory only,
is never logged, and a wrong or missing one counts against the sender's address in the
sign-in limiter. Whoever gets the code wrong would hand a stranger the admin account, so every
refusal happens before anything is stored, and the store itself re-checks that no admin exists
inside the one locked section that adds the user: two racers make one 201 and one 409.
"""

from __future__ import annotations

import hmac
import json
import secrets
import sys
import threading
from collections.abc import Callable, Mapping
from typing import Any, Final

from ...cli.render import write_line
from ...constants import TAG_ERROR, TAG_NOTE, ExitCode
from ...kernel.cli_contract import CliCommand, CliRequest
from ...kernel.client_origin import client_address
from ...kernel.context import CoreContext
from ...kernel.ipc import DISCOVERY_NAME, IpcDiscovery, IpcRequest, IpcResponse, IpcRoute
from ...kernel.passwords import PasswordError, check_strength
from ...kernel.signin_limit import SignInLimiter
from ...kernel.user_names import AdminExists, UserError
from ...kernel.user_passwords import has_admin
from ...kernel.users import OWNER_NAME, UserStore
from .caller_rules import refuse_over_rpc
from .login_cli import console_url, link_command
from .sign_in_settings import sign_in_settings
from .sign_in_shared import (
    MAX_FIELD,
    request_facts,
    session_cookie,
    strict_refusal,
    too_many_tries,
)
from .token_session import token_policy

__all__ = [
    "SETUP_CODE_PATH",
    "SETUP_PATH",
    "SetupCode",
    "announce_setup",
    "code_required",
    "first_account_routes",
    "sign_in_commands",
    "watch_start",
]
SETUP_PATH: Final[str] = "/api/v1/ui/setup"
SETUP_CODE_PATH: Final[str] = "/api/v1/ui/setup-code"
CODE_DIGITS: Final[int] = 6
LIMIT_KEY: Final[str] = "!setup"
"""The limiter's name key for wrong codes: no user name can look like it (names start a-z0-9)."""
NO_CODE: Final[str] = "the setup code is wrong or missing"


class SetupCode:
    """The 6-digit code that lets another device make the first account; in memory only."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._code = ""

    def current(self) -> str:
        """Return this daemon start's code, made on first use."""
        with self._lock:
            if not self._code:
                self._code = f"{secrets.randbelow(10**CODE_DIGITS):0{CODE_DIGITS}d}"
            return self._code

    def matches(self, code: str) -> bool:
        """True when *code* is the current code; digits only, spaces ignored, constant time."""
        text = "".join(str(code)[:MAX_FIELD].split())
        digits = text if text.isascii() and text.isdigit() else "x"  # never equal to 6 digits
        return hmac.compare_digest(digits.encode("ascii"), self.current().encode("ascii"))


def spaced(code: str) -> str:
    """Return *code* the way it is shown: '123 456'."""
    return f"{code[:3]} {code[3:]}".strip()


def code_required(context: CoreContext, facts: Mapping[str, Any]) -> bool:
    """True when this request must bring the code: not local, and the switch is not off."""
    return bool(context.config.get_bool("core.ui.setup_code", True) and not facts["local"])


def _store(context: CoreContext) -> UserStore | None:
    return getattr(getattr(context.chassis, "ipc", None), "users", None)


def _audit(context: CoreContext, outcome: str, name: str, address: str) -> None:
    """Tell the audit log who tried to set up; never the password or the code."""
    server = getattr(context.chassis, "ipc", None)
    if server is not None:
        server.audit_event("ui.setup", None, outcome, detail={"user": name}, address=address)


def _fields(request: IpcRequest) -> tuple[str, str, str] | None:
    """Return (name, password, code) from the JSON body only, None when it is malformed."""
    if {"password", "code", "name"} & set(request.query):
        return None
    body = request.payload if isinstance(request.payload, Mapping) else {}
    name, password, code = body.get("name", ""), body.get("password", ""), body.get("code", "")
    if not all(isinstance(x, str) for x in (name, password, code)):
        return None
    return name.strip()[:MAX_FIELD], password, code


def _refusal(context: CoreContext, facts: Mapping[str, Any]) -> Any:
    """Refuse before anything is stored when the new admin could not sign in or http is barred."""
    found = sign_in_settings(context.config, context.logs)
    if "password" not in found.methods:
        return 403, {"error": "password sign-in is off", "hint": "core.ui.sign_in"}
    if not token_policy(context.config)["cookie"]:
        return 403, {"error": "cookie sessions are off", "hint": "core.ipc.ui_token_cookie: true"}
    return strict_refusal(dict(facts))


def _setup_route(
    request: IpcRequest, context: CoreContext, setup: SetupCode, limiter: SignInLimiter
) -> Any:
    found = sign_in_settings(context.config, context.logs)
    facts = request_facts(request, context, found)
    users = _store(context)
    if users is None:
        return 404, {"error": "no user store here"}
    if has_admin(users):
        return 409, {"error": "setup is already done; sign in"}
    refused = _refusal(context, facts)
    fields = _fields(request)
    if refused is not None or fields is None:
        return refused or (400, {"error": "send name, password and code (text) in the JSON body"})
    name, password, code = fields
    address = client_address(request.peer, request.headers or {}, found.trusted)
    if code_required(context, facts):
        wrong = _code_refusal(context, setup, limiter, code, address)
        if wrong is not None:
            return wrong
    try:
        token = users.add(name, "admin", check_strength(password), unless_admin=True)
    except AdminExists as exc:
        return 409, {"error": str(exc)}
    except (UserError, PasswordError) as exc:
        return 400, {"error": str(exc)}
    _audit(context, "ok", name, address)
    line = session_cookie(request, context, name, facts["secure"], remember=False)
    return IpcResponse.text(
        json.dumps({"user": name, "role": "admin", "token": token}),
        status=201,
        content_type="application/json",
        headers=(("Cache-Control", "no-store"), *((("Set-Cookie", line),) if line else ())),
    )


def _code_refusal(
    context: CoreContext, setup: SetupCode, limiter: SignInLimiter, code: str, address: str
) -> Any:
    """Return the 429 or 403 answer for a wrong or missing code, None when it is right.

    Wrong codes share one limiter key besides the address: a botnet of many addresses still
    waits as one, the price being that strangers can hold remote setup back (local setup and
    'kdx ui setup-code' stay open).
    """
    wait = limiter.begin(LIMIT_KEY, address)
    if wait > 0:
        return too_many_tries(wait)
    right = setup.matches(code)
    limiter.settle(LIMIT_KEY, address, ok=right)
    if right:
        return None
    _audit(context, "wrong setup code", "?", address)
    return 403, {"error": NO_CODE, "hint": "run 'kdx ui setup-code' on the daemon's machine"}


def _code_route(request: IpcRequest, context: CoreContext, setup: SetupCode) -> Any:
    """Return the code to the owner token on the daemon's own machine, nobody else."""
    found = sign_in_settings(context.config, context.logs)
    caller = request.caller
    if caller is None or caller.name != OWNER_NAME or caller.source != "shared":
        return 403, {"error": "the setup code is for the owner token only"}
    if not request_facts(request, context, found)["local"]:
        return 403, {"error": "the setup code is shown on the daemon's own machine only"}
    users = _store(context)
    needed = users is not None and not has_admin(users)
    shown = needed and context.config.get_bool("core.ui.setup_code", True)
    return {"code": setup.current() if shown else "", "needed": needed}


def first_account_routes(
    module: str, context: Callable[[], CoreContext], setup: SetupCode, limiter: SignInLimiter
) -> tuple[IpcRoute, ...]:
    """Return the setup route (no token) and the route that shows the code (owner token)."""
    return (
        IpcRoute(
            path=SETUP_PATH,
            handler=lambda request: _setup_route(request, context(), setup, limiter),
            methods=("POST",),
            auth=False,
            module=module,
            summary="make the first admin from {name, password, code} while none exists; "
            "201 with the token shown once, 409 when done, 403 for a wrong code",
        ),
        IpcRoute(
            path=SETUP_CODE_PATH,
            handler=lambda request: _code_route(request, context(), setup),
            module=module,
            role="admin",
            summary="the setup code ({code, needed}); owner token on the daemon's machine only",
        ),
    )


def announce_setup(context: CoreContext, setup: SetupCode) -> None:
    """At start, while nobody can administer: print where to open the console and the code.

    The code goes to the terminal only; the log line says it exists, never what it is.
    """
    server = getattr(context.chassis, "ipc", None)
    users, discovery = getattr(server, "users", None), getattr(server, "discovery", None)
    if users is None or discovery is None or has_admin(users):
        return
    url = console_url(discovery)
    wants = context.config.get_bool("core.ui.setup_code", True)
    tail = f" — code {spaced(setup.current())}" if wants else ""
    write_line(f"{TAG_NOTE} first account: open {url}{tail}", stream=sys.stderr, raw=True)
    context.logs.get("web_console.setup").info(
        f"first account: open {url}" + (" (code on the terminal)" if wants else "")
    )
    if not wants and getattr(server, "lan_accessible", False):
        warning = "core.ui.setup_code is off: whoever opens the page first becomes admin"
        write_line(f"{TAG_ERROR} {warning}", stream=sys.stderr, raw=True)
        context.logs.get("web_console.setup").warning(warning)


def watch_start(context: CoreContext, setup: SetupCode) -> None:
    """Announce the first-account page whenever the control plane comes up."""
    context.bus.subscribe(
        "core.ipc.started", lambda _: announce_setup(context, setup), name="web_console.setup"
    )


def _setup_code_command(request: CliRequest) -> int:
    refuse_over_rpc(request)
    discovery = IpcDiscovery.load(request.context.paths.state_dir / DISCOVERY_NAME)
    if discovery is None or not discovery.is_process_alive():
        write_line(f"{TAG_ERROR} no daemon is running here; start one with 'kdx run'")
        return int(ExitCode.ERROR)
    try:
        status, body = discovery.request(SETUP_CODE_PATH)
    except OSError as exc:
        write_line(f"{TAG_ERROR} {exc}")
        return int(ExitCode.ERROR)
    if status != 200 or not isinstance(body, dict):
        reason = body.get("error") if isinstance(body, dict) else ""
        write_line(f"{TAG_ERROR} {reason or f'HTTP {status}'}")
        return int(ExitCode.ERROR)
    if not body.get("needed"):
        write_line("no setup needed: an admin exists")
    elif body.get("code"):
        write_line(f"setup code: {spaced(str(body['code']))}")
    else:
        write_line("setup needed; no code is asked (core.ui.setup_code is off)")
    return int(ExitCode.SUCCESS)


def sign_in_commands(module_name: str) -> tuple[CliCommand, ...]:
    """Return the terminal side of signing in: 'kdx ui link' and 'kdx ui setup-code'."""
    return (
        link_command(module_name),
        CliCommand(
            name="setup-code",
            help="Print the code that lets another device make the first account.",
            module_name=module_name,
            handler=_setup_code_command,
            show_in_wizard=False,
        ),
    )
