"""What the password routes share: where a request comes from, the cookie answer, the 429."""

from __future__ import annotations

import json
from typing import Any, Final

from ...kernel.client_origin import is_local, is_secure
from ...kernel.context import CoreContext
from ...kernel.ipc import IpcRequest, IpcResponse
from ...kernel.owner_secret import shared_base
from ...kernel.ui_session import cookie_line, cookie_name, mint, session_limits, signing_key
from ...security.level import configured_level
from .sign_in_settings import SignInSettings
from .token_session import cookie_seconds, token_policy

MAX_FIELD: Final[int] = 1024


def request_facts(
    request: IpcRequest, context: CoreContext, found: SignInSettings
) -> dict[str, Any]:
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


def strict_refusal(facts: dict[str, Any]) -> Any:
    """Return the 403 answer when the strict level refuses this plain-http request, else None."""
    if facts["strict_refuses_http"]:
        return 403, {
            "error": "strict security level: sign in over https only",
            "hint": "serve the console over TLS ('kdx tls init', then 'kdx run --tls') "
            "or behind a proxy listed in core.ipc.trusted_proxies",
        }
    return None


def too_many_tries(wait: int) -> IpcResponse:
    """Return the 429 answer that tells the client to wait *wait* seconds."""
    return IpcResponse.text(
        json.dumps({"error": "too many wrong tries", "retry_after": wait}),
        status=429,
        content_type="application/json",
        headers=(("Retry-After", str(wait)),),
    )


def cookie_answer(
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
