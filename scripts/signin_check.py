#!/usr/bin/env python3
"""Drive the console's sign-in page in a headless browser, as a new person would.

    uv run --no-project --with playwright python scripts/signin_check.py [URL] [--home DIR]
        [--out DIR] [--chromium PATH]

Without URL the script makes a temporary project, starts its daemon on a free port (with
'uv run kdx' from this repository) and stops it at the end. With URL it drives that daemon,
which must be fresh (no account yet); --home names that daemon's project so 'kdx ui link' can
make a one-time link (without it the link step is skipped).

It checks: the first-account form (focus on the first field, a mismatch caught before
sending, the token shown once), the account's password change, signing out, a wrong and a
right password (Enter submits, the error is announced and focused), a one-time link opened in
the same tab without a reload, the setup code and the "not encrypted" note (sign-in info
faked in the browser), the page in Slovak, no horizontal scroll at 390 px, and that no
password reaches the address or the browser's storage. Screenshots (light, dark, 390 px wide)
go to --out [signin-check-out]; look at them.

Playwright is not a dependency of the package: run this with uv as above. The browser is
--chromium, else KDX_CHROMIUM, else /usr/bin/chromium, launched with --no-sandbox.
Exit codes: 0 clean, 1 problems found, 2 usage or setup error.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
NAME, PASSWORD, NEW_PASSWORD = "anna", "first-pass-42", "second-pass-43"
INFO = "/api/v1/ui/sign-in"
ON_GATE = (
    "(() => { const n = document.activeElement; return !n || n === document.body"
    " || document.getElementById('token-gate').contains(n); })()"
)
MODES: dict[str, dict[str, Any]] = {
    "light": {"viewport": {"width": 1280, "height": 800}, "color_scheme": "light"},
    "dark": {"viewport": {"width": 1280, "height": 800}, "color_scheme": "dark"},
    "narrow": {
        "viewport": {"width": 390, "height": 844},
        "color_scheme": "light",
        "is_mobile": True,
        "has_touch": True,
    },
}
# what a remote browser sees on a daemon reached over plain http (faked in the page)
REMOTE = {
    "methods": ["password", "link", "token"],
    "setup_needed": True,
    "setup_needs_code": True,
    "secure": False,
    "local": False,
    "public_url": "",
    "strict_refuses_http": False,
}


class Report:
    def __init__(self) -> None:
        self.problems: list[str] = []

    def expect(self, ok: bool, what: str) -> bool:
        print(f"[{'✓' if ok else '✗'}] {what}", flush=True)
        if not ok:
            self.problems.append(what)
        return ok


def kdx(home: Path, *args: str) -> subprocess.CompletedProcess[str]:
    command = ["uv", "run", "--project", str(REPO), "kdx", "--home", str(home)]
    return subprocess.run(
        [*command, "--no-log-file", "-y", *args], capture_output=True, text=True, timeout=180
    )


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def wait_for(url: str, seconds: float) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            origin = "/".join(url.split("/")[:3])
            with urllib.request.urlopen(origin + INFO, timeout=2) as answer:
                return bool(json.loads(answer.read()).get("methods"))
        except OSError:
            time.sleep(0.5)
    return False


def start_daemon(home: Path) -> tuple[subprocess.Popen[bytes], str]:
    port = free_port()
    log = (home / "daemon.log").open("wb")
    command = ["uv", "run", "--project", str(REPO), "kdx", "--home", str(home), "--no-log-file"]
    daemon = subprocess.Popen(
        [*command, "-y", "run", "--ipc-port", str(port)],
        stdout=log,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    return daemon, f"http://127.0.0.1:{port}/ui/"


def link_code(home: Path | None) -> str:
    if home is None:
        return ""
    found = re.search(r"#login=([\w-]+)", kdx(home, "ui", "link").stdout)
    return found.group(1) if found else ""


def run(url: str, home: Path | None, out: Path, chromium: str) -> list[str]:
    from playwright.sync_api import sync_playwright

    report = Report()
    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=chromium, args=["--no-sandbox"])

        def page_in(mode: str, locale: str = "en-US") -> Any:
            context = browser.new_context(**MODES[mode], locale=locale)
            page = context.new_page()
            page.set_default_timeout(8000)
            page.on("pageerror", lambda error: report.expect(False, f"script error: {error}"))
            return page

        def shot(page: Any, name: str) -> None:
            page.screenshot(path=str(out / f"{name}.png"))

        def focused(page: Any) -> str:
            return str(page.evaluate("document.activeElement && document.activeElement.id"))

        def no_side_scroll(page: Any, where: str) -> None:
            wide = page.evaluate(
                "[document.documentElement, document.getElementById('token-gate')]"
                ".some((n) => n.scrollWidth > n.clientWidth + 1)"
            )
            report.expect(not wide, f"{where}: no horizontal scroll at 390 px")

        def shown(page: Any, selector: str, what: str, timeout: int = 10000) -> bool:
            try:
                page.wait_for_selector(selector, state="visible", timeout=timeout)
            except Exception:  # a timeout is a finding, not a crash
                return report.expect(False, what)
            return report.expect(True, what)

        def gone(page: Any, what: str) -> bool:
            try:
                page.wait_for_selector("#token-gate", state="hidden", timeout=10000)
            except Exception:  # a timeout is a finding, not a crash
                return report.expect(False, what)
            return report.expect(True, what)

        def posts(page: Any) -> list[str]:
            sent: list[str] = []
            page.on("request", lambda r: sent.append(r.url) if r.method == "POST" else None)
            return sent

        def fake(page: Any, info: dict[str, Any]) -> None:
            page.route(f"**{INFO}", lambda route: route.fulfill(json=info))

        def step_1() -> None:
            # a fresh daemon offers the first account; focus waits in the first field
            for mode in MODES:
                page = page_in(mode)
                page.goto(url)
                if shown(
                    page, "#setup-form", f"{mode}: a fresh daemon shows the first-account form"
                ):
                    page.wait_for_timeout(300)
                    report.expect(
                        focused(page) == "setup-name", f"{mode}: focus is in the name field"
                    )
                    report.expect(
                        page.is_hidden("#setup-code-field"),
                        f"{mode}: no code asked on this machine",
                    )
                    shot(page, f"1-setup-{mode}")
                    if mode == "narrow":
                        no_side_scroll(page, "first-account form")
                page.context.close()

        def step_2() -> None:
            # a mismatch is caught in the page; the account is made; the token is shown once
            page = page_in("light")
            sent = posts(page)
            page.goto(url)
            shown(page, "#setup-form", "the first-account form again")
            page.fill("#setup-name", "Anna")
            page.fill("#setup-password", PASSWORD)
            page.fill("#setup-again", PASSWORD + "x")
            page.press("#setup-again", "Enter")
            shown(page, "#setup-error", "a mismatch shows a message")
            report.expect(
                "same" in page.inner_text("#setup-error"), "the message names the mismatch"
            )
            report.expect(focused(page) == "setup-error", "focus moves to the message")
            report.expect(not any("/setup" in item for item in sent), "a mismatch is never sent")
            shot(page, "2-setup-mismatch-light")
            page.fill("#setup-again", PASSWORD)
            page.click("#setup-form button[type=submit]")
            if shown(page, "#setup-done", "the account is made"):
                token = page.input_value("#setup-token")
                report.expect(len(token) > 20, "the new token is shown once")
                report.expect(
                    "CLI" in page.inner_text("#setup-done"), "the token says what it is for"
                )
                shot(page, "3-setup-done-light")
                page.click("#setup-continue")
            shown(page, "#ribbon .ribbon-item", "signed in after the first account")
            report.expect(page.is_hidden("#token-gate"), "the sign-in page is gone")

            # the person changes their own password in Settings > Account
            page.evaluate("location.hash = '#/settings/account'")
            if shown(page, "#account-old", "Settings has an Account screen with a password form"):
                page.fill("#account-old", PASSWORD)
                page.fill("#account-new", NEW_PASSWORD)
                page.fill("#account-again", NEW_PASSWORD)
                page.press("#account-again", "Enter")
                page.wait_for_timeout(1500)
                report.expect(
                    "changed" in page.inner_text("#account-done"), "the password is changed"
                )
                report.expect(page.is_hidden("#token-gate"), "this browser stays signed in")
                shot(page, "4-account-light")

            # sign out; a wrong password is refused, the right one signs in, Enter submits
            page.click("#state-pill")
            page.click("#conn button:has-text('Sign out')")
            if shown(page, "#signin-form", "signing out shows the sign-in form"):
                page.wait_for_timeout(300)
                report.expect(focused(page) == "signin-name", "focus is in the name field")
                report.expect(
                    "Signed out" in page.inner_text("#gate-status"), "the page says it signed out"
                )
                report.expect(page.is_checked("#signin-remember"), "Remember me is on by default")
                # signed out after a boot: the shell behind is full, its keys must stay asleep
                page.keyboard.press("Shift+Tab")
                report.expect(
                    page.evaluate(ON_GATE),
                    "signed out: Shift+Tab stays on the sign-in page",
                )
                page.focus("#signin-name")
                page.keyboard.press("Control+k")
                report.expect(
                    page.is_hidden("#palette") and focused(page) == "signin-name",
                    "signed out: Ctrl+K opens no palette behind the page",
                )
                page.focus("#gate-other summary")
                page.keyboard.press("?")
                report.expect(page.is_hidden("#shortcuts"), "signed out: ? opens no hidden sheet")
                page.fill("#signin-name", NAME)
                page.fill("#signin-password", "not-the-password")
                page.press("#signin-password", "Enter")
                shown(page, "#signin-error", "a wrong password shows a message")
                report.expect(
                    "wrong name or password" in page.inner_text("#signin-error").lower(),
                    "it says why",
                )
                report.expect(focused(page) == "signin-error", "focus moves to the message")
                shot(page, "5-signin-wrong-light")
                page.fill("#signin-password", NEW_PASSWORD)
                page.press("#signin-password", "Enter")
                gone(page, "the right password signs in: the sign-in page is gone")
            kept = page.evaluate("JSON.stringify([localStorage, sessionStorage, location.href])")
            report.expect(
                not any(secret in kept for secret in (PASSWORD, NEW_PASSWORD, "not-the-password")),
                "no password in the address or the browser's storage",
            )
            page.context.close()

        def step_3() -> None:
            # the sign-in form in every look
            for mode in MODES:
                page = page_in(mode)
                page.goto(url)
                if shown(page, "#signin-form", f"{mode}: the sign-in form"):
                    page.wait_for_timeout(300)
                    shot(page, f"6-signin-{mode}")
                    if mode == "narrow":
                        no_side_scroll(page, "sign-in form")
                        page.click("#gate-other summary")
                        shot(page, "6-signin-other-narrow")
                        no_side_scroll(page, "other ways to sign in")
                page.context.close()

        def step_4() -> None:
            # a one-time link opened in a tab that is already open signs in without a reload
            code = link_code(home)
            if code:
                page = page_in("light")
                page.goto(url)
                shown(page, "#signin-form", "the sign-in form before the link")
                page.evaluate("window.kdxNoReload = true")
                page.evaluate(f"location.hash = '#login={code}'")
                shown(page, "#ribbon .ribbon-item", "the link signs in", timeout=15000)
                report.expect(page.evaluate("window.kdxNoReload === true"), "without a reload")
                report.expect("login=" not in page.url, "the code is gone from the address")
                page.context.close()
            else:
                print("[i] no --home: the link step is skipped", flush=True)

        def step_5() -> None:
            # from another device over plain http: the code and the yellow note (info faked)
            for mode in MODES:
                page = page_in(mode)
                fake(page, REMOTE)
                posted = posts(page)
                page.goto(url)
                if shown(
                    page, "#setup-code-field", f"{mode}: another device is asked for the setup code"
                ):
                    report.expect(
                        page.is_visible("#gate-insecure"), f"{mode}: the not-encrypted note shows"
                    )
                    report.expect(
                        page.get_attribute("#setup-code", "inputmode") == "numeric"
                        and page.get_attribute("#setup-code", "autocomplete") == "one-time-code",
                        f"{mode}: the code field opens a number pad",
                    )
                    page.fill("#setup-name", NAME)
                    page.fill("#setup-password", PASSWORD)
                    page.fill("#setup-again", PASSWORD)
                    page.press("#setup-again", "Enter")
                    shown(page, "#setup-error", f"{mode}: a missing code is caught in the page")
                    report.expect(
                        not any("/setup" in item for item in posted),
                        f"{mode}: nothing sent without the code",
                    )
                    shot(page, f"7-setup-remote-{mode}")
                    if mode == "narrow":
                        no_side_scroll(page, "first account from another device")
                page.context.close()

        def step_6() -> None:
            # the strict level refuses passwords over plain http: the page says how to fix it
            page = page_in("light")
            fake(page, {**REMOTE, "setup_needed": False, "strict_refuses_http": True})
            page.goto(url)
            if shown(page, "#gate-insecure", "strict: the not-encrypted note shows"):
                report.expect(
                    page.is_hidden("#signin-form"), "strict: no password form over plain http"
                )
                text = page.inner_text("#gate-insecure")
                report.expect(
                    "kdx tls init" in text and "kdx run --tls" in text,
                    "strict: the note names the commands",
                )
                shot(page, "8-strict-light")
            page.context.close()

        def step_7() -> None:
            # the page follows the browser's language
            page = page_in("narrow", locale="sk-SK")
            page.goto(url)
            if shown(page, "#signin-form", "Slovak: the sign-in form"):
                page.wait_for_timeout(500)
                report.expect(
                    "Zapamätať" in page.inner_text("#signin-form"), "Slovak: the page speaks Slovak"
                )
                shot(page, "9-signin-sk-narrow")
                no_side_scroll(page, "Slovak sign-in form")
            page.context.close()

        def step_8() -> None:
            # the keyboard stays on the sign-in page: nothing hidden behind it takes focus
            page = page_in("light")
            page.goto(url)
            if shown(page, "#signin-form", "keyboard: the sign-in form"):
                page.wait_for_timeout(300)
                page.focus("#signin-name")
                page.keyboard.press("Shift+Tab")
                report.expect(page.evaluate(ON_GATE), "keyboard: Shift+Tab stays on the page")
                escaped = []
                for _ in range(30):
                    page.keyboard.press("Tab")
                    if not page.evaluate(ON_GATE):
                        escaped.append(focused(page) or "?")
                report.expect(not escaped, f"keyboard: Tab never leaves the page {escaped[:3]}")
                page.focus("#signin-password")
                page.keyboard.press("Control+k")
                report.expect(
                    page.is_hidden("#palette") and focused(page) == "signin-password",
                    "keyboard: Ctrl+K does not open the palette behind the page",
                )
                page.focus("#gate-other summary")
                page.keyboard.press("?")
                report.expect(page.is_hidden("#shortcuts"), "keyboard: ? opens no hidden sheet")
            page.context.close()

        for step in (step_1, step_2, step_3, step_4, step_5, step_6, step_7, step_8):
            try:
                step()
            except Exception as error:  # a missing element is a finding
                report.expect(False, f"{step.__name__} stopped: {str(error).splitlines()[0]}")
        browser.close()
    return report.problems


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("url", nargs="?", default="")
    parser.add_argument("--home", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=Path("signin-check-out"))
    parser.add_argument("--chromium", default=os.environ.get("KDX_CHROMIUM", "/usr/bin/chromium"))
    args = parser.parse_args(argv)
    if not Path(args.chromium).exists():
        print(f"[!] no browser at {args.chromium}", file=sys.stderr)
        return 2
    temp, daemon, home, url = None, None, args.home, args.url
    try:
        if not url:
            temp = Path(tempfile.mkdtemp(prefix="kdx-signin-"))
            home = temp
            daemon, url = start_daemon(temp)
            if not wait_for(url, 90):
                print(f"[!] the daemon did not start; see {temp / 'daemon.log'}", file=sys.stderr)
                return 2
        problems = run(url, home, args.out, args.chromium)
    finally:
        if daemon is not None:
            os.killpg(daemon.pid, signal.SIGTERM)
            daemon.wait(timeout=30)
        if temp is not None:
            shutil.rmtree(temp, ignore_errors=True)
    print(f"[{'✓' if not problems else '✗'}] {len(problems)} problem(s); screenshots in {args.out}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
