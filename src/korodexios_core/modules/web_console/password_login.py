"""Sign in with a name and a password: the public info route and the cookie route.

``GET /api/v1/ui/sign-in`` tells the sign-in page what to offer (no secret, no user names);
``POST /api/v1/ui/password-login`` trades a name and password for the same signed HttpOnly
session cookie the sign-in link gives. A wrong name, a wrong password and a user without a
password answer alike and do the same work; repeated failures wait (``kernel/signin_limit.py``).
"""

from __future__ import annotations

import json
from collections.abc import Callable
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
    found = sign_in_settings(context.config)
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
        server.audit_event(
            "ui.sign_in",
            None,
            "ok" if ok else "wrong name or password",
            detail={"user": user},
            address=address,
        )


def _refusal(found: SignInSettings, facts: dict[str, Any]) -> Any:
    if "password" not in found.methods:
        return 403, {"error": "password sign-in is off", "hint": "core.ui.sign_in"}
    if facts["strict_refuses_http"]:
        return 403, {
            "error": "strict security level: sign in over https only",
            "hint": "serve the console over TLS ('kdx tls init', then 'kdx run --tls') "
            "or behind a proxy listed in core.ipc.trusted_proxies",
        }
    return None


def _login_route(request: IpcRequest, limiter: SignInLimiter, context: CoreContext) -> Any:
    found = sign_in_settings(context.config)
    facts = _facts(request, context, found)
    refused = _refusal(found, facts)
    if refused is not None:
        return refused
    headers = request.headers or {}
    name, password = request.argument("name", ""), request.argument("password", "")
    name = name.strip() if isinstance(name, str) else ""
    password = password if isinstance(password, str) else ""
    address = client_address(request.peer, headers, found.trusted)
    key = name[:MAX_FIELD]
    wait = limiter.wait(key, address)
    if wait > 0:
        return IpcResponse.text(
            json.dumps({"error": "too many wrong tries", "retry_after": wait}),
            status=429,
            content_type="application/json",
            headers=(("Retry-After", str(wait)),),
        )
    server = getattr(context.chassis, "ipc", None)
    users = getattr(server, "users", None)
    user = check_password(users, key, password[:MAX_FIELD]) if users is not None else None
    if user is None or len(password) > MAX_FIELD:
        limiter.failed(key, address)
        _record(context, key, address, False)
        return 401, {"error": WRONG}
    limiter.succeeded(key, address)
    return _cookie_answer(request, context, user.name, facts["secure"], address)


def _cookie_answer(
    request: IpcRequest, context: CoreContext, user: str, secure: bool, address: str
) -> Any:
    """Mint the session cookie for *user* and answer with it."""
    limits, policy = session_limits(context.config), token_policy(context.config)
    server = getattr(context.chassis, "ipc", None)
    skey = signing_key(user, shared_base(server), getattr(server, "users", None), limits)
    if not policy["cookie"] or not skey:
        return 403, {"error": "cookie sessions are off", "hint": "core.ipc.ui_token_cookie: true"}
    headers = request.headers or {}
    idle, cap, _ = limits
    seconds = cookie_seconds(
        policy, 0, persistent=bool(request.argument("remember", False)), idle=idle
    )
    value = mint(user, skey, seconds, idle=idle, cap=cap)
    line = cookie_line(cookie_name(headers), value, seconds, secure=secure)
    _record(context, user, address, True)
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
    module: str, context: Callable[[], CoreContext], codes: Any
) -> tuple[IpcRoute, ...]:
    """Return every way into the console: the link routes and the password routes."""
    return (
        *login_routes(module, context, codes),
        *password_routes(module, context, SignInLimiter()),
    )
