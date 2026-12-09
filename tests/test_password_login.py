"""Sign in with a name and a password: the info route, the cookie route, the gates."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from korodexios_core.kernel.chassis import Chassis
from korodexios_core.kernel.ipc import TOKEN_HEADER
from korodexios_core.kernel.user_passwords import set_password
from korodexios_core.modules.web_console.login_link import LOGIN_CODE_PATH, LOGIN_PATH
from korodexios_core.modules.web_console.password_login import (
    PASSWORD_LOGIN_PATH,
    SIGN_IN_INFO_PATH,
)
from korodexios_core.modules.web_console.sign_in_settings import sign_in_settings
from korodexios_core.modules.web_console.token_session import SESSION_PATH

from .test_console_token import TOKEN, build, call

PASSWORD = "correct horse battery"
WRONG = "not-the-password-xyz"


def _daemon(project_root: Path, **overrides: Any) -> Chassis:
    built = build(project_root, **overrides)
    assert built.ipc is not None and built.ipc.users is not None
    built.ipc.users.add("alice", "operator")
    set_password(built.ipc.users, "alice", PASSWORD)
    built.ipc.users.add("bob", "viewer")  # no password
    built.ipc.users.add("boss", "admin")
    return built


@pytest.fixture
def chassis(project_root: Path) -> Iterator[Chassis]:
    built = _daemon(project_root)
    yield built
    built.shutdown()


def _login(chassis: Chassis, name: str, password: str, headers: Any = None, **extra: Any) -> Any:
    body = {"name": name, "password": password, **extra}
    return call(chassis, "POST", PASSWORD_LOGIN_PATH, headers or {}, body)


def test_the_right_password_gives_a_cookie_whoami_accepts(chassis: Chassis) -> None:
    status, data, response = _login(chassis, "alice", PASSWORD, remember=True)
    assert status == 200 and data == {"authenticated": True, "user": "alice"}
    line = response.getheader("Set-Cookie") or ""
    assert "HttpOnly" in line and "Max-Age=" in line and "Secure" not in line
    pair = line.split(";", 1)[0]
    assert PASSWORD not in line
    status, who, _ = call(chassis, "GET", "/api/v1/whoami", {"Cookie": pair})
    assert status == 200 and who["name"] == "alice"


def test_without_remember_the_cookie_has_no_max_age(chassis: Chassis) -> None:
    status, _, response = _login(chassis, "alice", PASSWORD, remember=False)
    assert status == 200
    assert "Max-Age" not in (response.getheader("Set-Cookie") or "")


def test_unknown_wrong_and_passwordless_answer_alike(chassis: Chassis) -> None:
    answers = [
        _login(chassis, "alice", WRONG)[:2],
        _login(chassis, "nobody", WRONG)[:2],
        _login(chassis, "bob", WRONG)[:2],
    ]
    assert all(a == (401, {"error": "wrong name or password"}) for a in answers)


def test_after_six_wrong_tries_the_next_one_waits(chassis: Chassis) -> None:
    for _ in range(6):  # five are free; the sixth failure starts the wait
        assert _login(chassis, "alice", WRONG)[0] == 401
    status, data, response = _login(chassis, "alice", PASSWORD)
    assert status == 429 and data["retry_after"] > 0
    assert int(response.getheader("Retry-After") or 0) == data["retry_after"]


def test_strict_refuses_plain_http_from_afar(project_root: Path) -> None:
    built = _daemon(project_root, **{"core.security.level": "strict"})
    try:
        far = {"X-Forwarded-For": "203.0.113.9"}
        status, data, _ = _login(built, "alice", PASSWORD, far)
        assert status == 403 and "kdx tls init" in data["hint"]
        status, info, _ = call(built, "GET", SIGN_IN_INFO_PATH, far)
        assert info["strict_refuses_http"] is True and info["local"] is False
        assert _login(built, "alice", PASSWORD)[0] == 200, "loopback itself is fine"
    finally:
        built.shutdown()


def test_strict_accepts_https_through_a_trusted_proxy(project_root: Path) -> None:
    built = _daemon(
        project_root,
        **{"core.security.level": "strict", "core.ipc.trusted_proxies": ["127.0.0.1"]},
    )
    try:
        proxied = {"X-Forwarded-For": "203.0.113.9", "X-Forwarded-Proto": "https"}
        status, _, response = _login(built, "alice", PASSWORD, proxied)
        assert status == 200 and "Secure" in (response.getheader("Set-Cookie") or "")
        assert _login(built, "alice", PASSWORD)[0] == 403, "a declared proxy: nothing is local"
    finally:
        built.shutdown()


def test_the_info_route_holds_no_secret_and_no_names(chassis: Chassis) -> None:
    status, info, _ = call(chassis, "GET", SIGN_IN_INFO_PATH)
    assert status == 200
    assert info == {
        "methods": ["password", "link", "token"],
        "setup_needed": False,
        "setup_needs_code": False,
        "secure": False,
        "local": True,
        "public_url": "",
        "strict_refuses_http": False,
    }
    assert "alice" not in str(info) and TOKEN not in str(info)


def test_setup_is_needed_while_no_admin_exists(project_root: Path) -> None:
    built = build(project_root)
    try:
        _, info, _ = call(built, "GET", SIGN_IN_INFO_PATH)
        assert info["setup_needed"] is True and info["setup_needs_code"] is False
        _, far, _ = call(built, "GET", SIGN_IN_INFO_PATH, {"X-Forwarded-For": "203.0.113.9"})
        assert far["setup_needs_code"] is True
    finally:
        built.shutdown()


def test_sign_in_without_password_is_refused(project_root: Path) -> None:
    built = _daemon(project_root, **{"core.ui.sign_in": ["token"]})
    try:
        assert _login(built, "alice", PASSWORD)[0] == 403
        assert call(built, "POST", LOGIN_PATH, {}, {"code": "x"})[0] == 403
        assert call(built, "POST", LOGIN_CODE_PATH, {TOKEN_HEADER: TOKEN}, {})[0] == 403
        status, _, _ = call(built, "POST", SESSION_PATH, {TOKEN_HEADER: TOKEN}, {})
        assert status == 200
    finally:
        built.shutdown()


def test_without_token_the_token_cookie_is_refused_but_the_header_works(
    project_root: Path,
) -> None:
    built = _daemon(project_root, **{"core.ui.sign_in": ["password", "link"]})
    try:
        assert call(built, "POST", SESSION_PATH, {TOKEN_HEADER: TOKEN}, {})[0] == 403
        assert call(built, "GET", "/api/v1/status", {TOKEN_HEADER: TOKEN})[0] == 200
        assert _login(built, "alice", PASSWORD)[0] == 200
    finally:
        built.shutdown()


def test_the_password_reaches_no_log_and_no_event(
    chassis: Chassis, caplog: pytest.LogCaptureFixture
) -> None:
    seen: list[Any] = []
    chassis.context.bus.subscribe("*", seen.append, name="t")
    with caplog.at_level(logging.DEBUG):
        _login(chassis, "alice", WRONG)
        _login(chassis, "alice", PASSWORD)
    assert WRONG not in caplog.text and PASSWORD not in caplog.text
    events = [e for e in seen if e.name == "ui.sign_in"]
    assert [e.payload["ok"] for e in events] == [False, True]
    assert events[0].payload["user"] == "alice" and events[0].payload["address"]
    assert WRONG not in repr(seen) and PASSWORD not in repr(seen)


def test_bad_proxy_settings_are_reported_not_fatal(
    project_root: Path, caplog: pytest.LogCaptureFixture
) -> None:
    built = _daemon(
        project_root, **{"core.ipc.trusted_proxies": ["nonsense"], "core.ui.public_url": "ftp://x"}
    )
    try:
        with caplog.at_level(logging.WARNING):
            settings = sign_in_settings(built.context.config)
            sign_in_settings(built.context.config)
        assert settings.trusted == () and settings.public_url == "" and not settings.proxied
        assert caplog.text.count("trusted_proxies") == 1
        assert _login(built, "alice", PASSWORD)[0] == 200
    finally:
        built.shutdown()
