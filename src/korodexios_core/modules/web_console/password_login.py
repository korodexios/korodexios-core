"""Sign in with a name and a password: the public info route and the cookie route.

``GET /api/v1/ui/sign-in`` tells the sign-in page what to offer (no secret, no user names);
``POST /api/v1/ui/password-login`` trades a name and password for the same signed HttpOnly
session cookie the sign-in link gives. A wrong name, a wrong password and a user without a
password answer alike and do the same work; repeated failures wait (``kernel/signin_limit.py``).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from typing import Any, Final

from ...kernel.client_origin import client_address, is_local, is_secure
from ...kernel.context import CoreContext
from ...kernel.ipc import IpcRequest, IpcResponse, IpcRoute
from ...kernel.owner_secret import shared_base
from ...kernel.signin_limit import SignInLimiter
from ...kernel.ui_session import cookie_line, cookie_name, mint, session_limits, signing_key
from ...kernel.user_passwords import check_password, has_admin
from ...security.level import configured_level
from .login_link import login_routes
from .sign_in_settings import SignInSettings, sign_in_settings
from .token_session import cookie_seconds, token_policy

__all__ = [
    "PASSWORD_LOGIN_PATH",
    "SIGN_IN_INFO_PATH",
    "SignInLimiter",
    "password_routes",
    "sign_in_routes",
]
SIGN_IN_INFO_PATH: Final[str] = "/api/v1/ui/sign-in"
PASSWORD_LOGIN_PATH: Final[str] = "/api/v1/ui/password-login"
WRONG: Final[str] = "wrong name or password"
MAX_FIELD: Final[int] = 1024


def _facts(request: IpcRequest, context: CoreContext, found: SignInSettings) -> dict[str, Any]:
    """Return where this request comes from: local, secure, and whether strict refuses it."""
    headers, peer = request.headers or {}, request.peer
    local = is_local(peer, headers, proxied=found.proxied)
    secure = is_secure(
        peer,
        headers,
        tls=context.config.get_bool("core.ipc.tls", False),
        trusted=found.trusted,
        public_url=found.public_url,
    )
    strict = configured_level(context.config) == "strict"
    return {
        "local": local,
        "secure": secure,
        "strict_refuses_http": strict and not secure and not local,
    }


def _info_route(request: IpcRequest, context: CoreContext) -> dict[str, Any]:
    found = sign_in_settings(context.config, context.logs)
    facts = _facts(request, context, found)
    users = getattr(getattr(context.chassis, "ipc", None), "users", None)
    needed = users is not None and not has_admin(users)
    wants_code = context.config.get_bool("core.ui.setup_code", True)
    return {
        "methods": list(found.methods),
        "setup_needed": needed,
        "setup_needs_code": needed and wants_code and not facts["local"],
        "secure": facts["secure"],
        "local": facts["local"],
        "public_url": found.public_url,
        "strict_refuses_http": facts["strict_refuses_http"],
    }


def _record(context: CoreContext, user: str, address: str, ok: bool) -> None:
    """Tell the bus and the audit log who tried; never the password."""
    context.bus.publish("ui.sign_in", {"user": user, "address": address, "ok": ok}, source="ui")
    server = getattr(context.chassis, "ipc", None)
    if server is not None:
        outcome = "ok" if ok else "wrong name or password"
        server.audit_event("ui.sign_in", None, outcome, detail={"user": user}, address=address)


def _refusal(context: CoreContext, found: SignInSettings, facts: dict[str, Any]) -> Any:
    if "password" not in found.methods:
        return 403, {"error": "password sign-in is off", "hint": "core.ui.sign_in"}
    if not token_policy(context.config)["cookie"]:
        return 403, {"error": "cookie sessions are off", "hint": "core.ipc.ui_token_cookie: true"}
    if facts["strict_refuses_http"]:
        return 403, {
            "error": "strict security level: sign in over https only",
            "hint": "serve the console over TLS ('kdx tls init', then 'kdx run --tls') "
            "or behind a proxy listed in core.ipc.trusted_proxies",
        }
    return None


def _fields(request: IpcRequest) -> tuple[str, str, bool] | None:
    """Return (name, password, remember) from the body only, None when the request is malformed.

    The query string is never read: it reaches request logs, a body does not.
    """
    if "password" in request.query:
        return None
    body = request.payload if isinstance(request.payload, Mapping) else {}
    remember = body.get("remember", False)
    name, password = body.get("name", ""), body.get("password", "")
    if not isinstance(remember, bool):
        return None
    return (
        name.strip()[:MAX_FIELD] if isinstance(name, str) else "",
        password if isinstance(password, str) else "",
        remember,
    )


def _login_route(request: IpcRequest, limiter: SignInLimiter, context: CoreContext) -> Any:
    found = sign_in_settings(context.config, context.logs)
    facts = _facts(request, context, found)
    refused = _refusal(context, found, facts)
    if refused is not None:
        return refused
    fields = _fields(request)
    if fields is None:
        return 400, {"error": "send name, password and remember (true or false) in the JSON body"}
    name, password, remember = fields
    address = client_address(request.peer, request.headers or {}, found.trusted)
    wait = limiter.begin(name, address)
    if wait > 0:
        return IpcResponse.text(
            json.dumps({"error": "too many wrong tries", "retry_after": wait}),
            status=429,
            content_type="application/json",
            headers=(("Retry-After", str(wait)),),
        )
    users = getattr(getattr(context.chassis, "ipc", None), "users", None)
    user = check_password(users, name, password[:MAX_FIELD]) if users is not None else None
    if user is None or len(password) > MAX_FIELD:
        _record(
            context,
            name if user is not None or (users and users.get(name)) else "?",
            address,
            False,
        )
        limiter.settle(name, address, ok=False)
        return 401, {"error": WRONG}
    limiter.settle(name, address, ok=True)
    answer = _cookie_answer(request, context, user.name, facts["secure"], remember)
    if isinstance(answer, IpcResponse):
        _record(context, user.name, address, True)
    return answer


def _cookie_answer(
    request: IpcRequest,
    context: CoreContext,
    user: str,
    secure: bool,
    remember: bool,
) -> Any:
    """Mint the session cookie for *user* and answer with it."""
    limits, policy = session_limits(context.config), token_policy(context.config)
    server = getattr(context.chassis, "ipc", None)
    skey = signing_key(user, shared_base(server), getattr(server, "users", None), limits)
    if not policy["cookie"] or not skey:
        return 403, {"error": "cookie sessions are off", "hint": "core.ipc.ui_token_cookie: true"}
    headers = request.headers or {}
    idle, cap, _ = limits
    seconds = cookie_seconds(policy, 0, persistent=remember, idle=idle)
    value = mint(user, skey, seconds, idle=idle, cap=cap)
    line = cookie_line(cookie_name(headers), value, seconds, secure=secure)
    return IpcResponse.text(
        json.dumps({"authenticated": True, "user": user}),
        content_type="application/json",
        headers=(("Set-Cookie", line),),
    )


def password_routes(
    module: str, context: Callable[[], CoreContext], limiter: SignInLimiter
) -> tuple[IpcRoute, ...]:
    """Return the sign-in info route and the password route; neither needs a token."""
    return (
        IpcRoute(
            path=SIGN_IN_INFO_PATH,
            handler=lambda request: _info_route(request, context()),
            auth=False,
            module=module,
            summary="what the sign-in page may offer ({methods, setup_needed, secure, local, "
            "...}); holds no secret and no user names",
        ),
        IpcRoute(
            path=PASSWORD_LOGIN_PATH,
            handler=lambda request: _login_route(request, limiter, context()),
            methods=("POST",),
            auth=False,
            module=module,
            summary="trade {name, password, remember} for the session cookie; 429 after "
            "repeated wrong tries",
        ),
    )


def sign_in_routes(
    module: str, context: Callable[[], CoreContext], codes: Any, limiter: SignInLimiter
) -> tuple[IpcRoute, ...]:
    """Return every way into the console: the link routes and the password routes."""
    return (
        *login_routes(module, context, codes),
        *password_routes(module, context, limiter),
    )
