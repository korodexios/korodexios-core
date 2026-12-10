#!/usr/bin/env python3
"""Look at the shell's bubbles in a headless browser: phone, tablet and desktop, light and dark.

    uv run --no-project --with playwright python scripts/ui_check.py [URL] [--home DIR]
        [--out DIR] [--modes phone,tablet,desktop] [--chromium PATH]

Without URL the script makes a temporary project with the invented "tickets" area from
tests/fixtures (counts: waiting 3, error 1, done 9 on the area; its panels add a running and a
warning count of 120), starts its daemon on a free port and stops it at the end. With URL it
drives that daemon (which must have the same area) and --home names its project so
'kdx ui link' can sign the browser in.

It checks: the area has one ribbon bubble in the colour of the most severe state and an
accessible label that names the counts; the side list shows at most three bubbles in severity
order, "99+" for a large number, a title on each, an icon in each, and none for "ok" or "done";
panels without counts and a count route that fails show nothing; a failing route is asked
less and less often (the page clock is moved forward, no waiting); the page logs no error.
Screenshots (every mode, light and dark) go to --out [ui-check-out]; look at them.

This is the maintained check; scripts/ui-check.mjs is the older node walker over every panel.
Playwright is not a dependency of the package: run this with uv as above. The browser is
--chromium, else KDX_CHROMIUM, else /usr/bin/chromium, launched with --no-sandbox.
Exit codes: 0 clean, 1 problems found, 2 usage or setup error.
"""

from __future__ import annotations

import argparse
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
FIXTURES = REPO / "tests" / "fixtures"
MODES: dict[str, dict[str, Any]] = {
    "phone": {
        "viewport": {"width": 390, "height": 844},
        "is_mobile": True,
        "has_touch": True,
    },
    "tablet": {"viewport": {"width": 820, "height": 1180}, "has_touch": True},
    "desktop": {"viewport": {"width": 1440, "height": 900}},
}
OPEN_COUNTS = "**/api/v1/tickets/open/counts"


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


def start_daemon(home: Path) -> tuple[subprocess.Popen[bytes], str]:
    (home / "kdx.yml").write_text(
        f"core:\n  log:\n    file_enabled: false\n  modules:\n    extra_paths: ['{FIXTURES}']\n",
        encoding="utf-8",
    )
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


def wait_for(url: str, seconds: float) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            with urllib.request.urlopen("/".join(url.split("/")[:3]) + "/health", timeout=2):
                return True
        except OSError:
            time.sleep(0.5)
    return False


def link_code(home: Path | None) -> str:
    if home is None:
        return ""
    found = re.search(r"#login=([\w-]+)", kdx(home, "ui", "link").stdout)
    return found.group(1) if found else ""


def run(url: str, home: Path | None, out: Path, chromium: str, modes: list[str]) -> list[str]:
    from playwright.sync_api import sync_playwright

    report = Report()
    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=chromium, args=["--no-sandbox"])
        saved: dict[str, Any] = {}

        def open_page(mode: str, scheme: str, clock: bool = False) -> Any:
            context = browser.new_context(**MODES[mode], color_scheme=scheme, **saved)
            page = context.new_page()
            page.set_default_timeout(8000)
            page.problems = []  # type: ignore[attr-defined]
            page.on("pageerror", lambda error: page.problems.append(f"script error: {error}"))
            page.on(
                "console",
                lambda m: page.problems.append(f"console: {m.text}") if m.type == "error" else None,
            )
            if clock:
                page.clock.install()
            return page

        def sign_in() -> None:
            page = open_page("desktop", "light")
            code = link_code(home)
            page.goto(url + (f"#login={code}" if code else ""))
            page.wait_for_selector("#ribbon .ribbon-item", state="visible", timeout=30000)
            saved["storage_state"] = page.context.storage_state()
            page.context.close()

        def goto_tickets(page: Any) -> None:
            page.goto(url)
            page.wait_for_selector("#ribbon .ribbon-item[data-area=tickets]", timeout=30000)
            page.wait_for_selector("#ribbon [data-area=tickets] .bubble", timeout=10000)
            page.wait_for_timeout(700)  # the first-run tour opens after a moment; close it
            if page.locator(".tour").count():
                page.keyboard.press("Escape")

        def look(mode: str, scheme: str) -> None:
            where = f"{mode} {scheme}"
            page = open_page(mode, scheme)
            goto_tickets(page)
            item = page.locator("#ribbon [data-area=tickets]")
            bubbles = item.locator(".bubble")
            report.expect(bubbles.count() == 1, f"{where}: one ribbon bubble on the area")
            klass = bubbles.first.get_attribute("class") or ""
            report.expect("state-error" in klass, f"{where}: the ribbon bubble is the error colour")
            report.expect(
                bubbles.first.inner_text().strip() == "4",
                f"{where}: the ribbon bubble sums the shown states (4)",
            )
            label = item.get_attribute("aria-label") or ""
            report.expect(
                "Waiting for you: 3" in label and "Errors: 1" in label and "done" not in label.lower(),
                f"{where}: the menu item says it in words ({label!r})",
            )
            report.expect(
                page.locator("#ribbon .bubble").count() == 1,
                f"{where}: no bubble on areas without counts",
            )
            page.screenshot(path=str(out / f"{mode}-{scheme}-1-ribbon.png"))
            item.click()
            if page.locator("#btn-list").is_visible():  # a phone opens the list on a tap
                page.click("#btn-list")
            page.wait_for_selector("#side-body .tree-node .bubble", timeout=10000)
            row = page.locator("#side-body .tree-node[data-panel=open]")
            kinds = [
                (b.get_attribute("class") or "").split("state-")[-1]
                for b in row.locator(".bubble").all()
            ]
            report.expect(
                kinds == ["error", "waiting", "warning"],
                f"{where}: up to three bubbles, most severe first {kinds}",
            )
            report.expect(
                row.locator(".bubble.state-warning .n").inner_text() == "99+",
                f"{where}: 120 is shown as 99+",
            )
            titles = [b.get_attribute("title") or "" for b in row.locator(".bubble").all()]
            report.expect(
                titles[1] == "Waiting for you: 3" and titles[2] == "Warnings: 120",
                f"{where}: each bubble has a title {titles}",
            )
            report.expect(
                row.locator(".bubble svg").count() == 3,
                f"{where}: each bubble has an icon, not colour alone",
            )
            report.expect(
                page.locator("#side-body .tree-node[data-panel=archive] .bubble").count() == 0
                and page.locator("#side-body .tree-node[data-panel=notes] .bubble").count() == 0
                and page.locator(".bubble.state-done, .bubble.state-ok").count() == 0,
                f"{where}: done, ok and panels without counts have no bubble",
            )
            page.screenshot(path=str(out / f"{mode}-{scheme}-2-side.png"))
            report.expect(not page.problems, f"{where}: no console or script error {page.problems}")  # type: ignore[attr-defined]
            page.context.close()

        def backoff() -> None:
            # a route that fails shows no bubble and is asked less and less often
            page = open_page("desktop", "light", clock=True)
            asked: list[int] = []

            def fail(route: Any) -> None:
                asked.append(1)
                route.fulfill(status=500, json={"error": "boom"})

            page.route(OPEN_COUNTS, fail)
            page.goto(url)
            page.wait_for_selector("#ribbon .ribbon-item[data-area=tickets]", timeout=30000)
            page.locator("#ribbon [data-area=tickets]").click()
            page.wait_for_selector("#side-body .tree-node[data-panel=open]")
            for _ in range(6):
                page.clock.run_for(15000)
                page.wait_for_timeout(150)
            report.expect(
                page.locator("#side-body .tree-node[data-panel=open] .bubble").count() == 0,
                "a failing counts route shows no bubble",
            )
            report.expect(
                1 <= len(asked) <= 4,
                f"a failing counts route is asked less and less often ({len(asked)} of 7 rounds)",
            )
            page.context.close()

        def junk() -> None:
            # numbers that are not numbers never make a bubble; a digit string does
            page = open_page("desktop", "light")
            body = '{"error":"x","waiting":-2,"warning":true,"running":"Infinity","ok":[3],"done":1e309}'
            page.route(OPEN_COUNTS, lambda r: r.fulfill(body=body, content_type="application/json"))
            page.goto(url)
            page.wait_for_selector("#ribbon .ribbon-item[data-area=tickets]", timeout=30000)
            page.locator("#ribbon [data-area=tickets]").click()
            page.wait_for_selector("#side-body .tree-node[data-panel=open]")
            page.wait_for_timeout(500)
            report.expect(
                page.locator("#side-body .tree-node[data-panel=open] .bubble").count() == 0,
                "junk values (text, negative, true, Infinity, array) make no bubble",
            )
            page.unroute(OPEN_COUNTS)
            page.route(OPEN_COUNTS, lambda r: r.fulfill(json={"waiting": "4"}))
            page.reload()
            page.wait_for_selector("#side-body .tree-node[data-panel=open] .bubble", timeout=10000)
            report.expect(
                page.locator("#side-body .tree-node[data-panel=open] .bubble .n").first.inner_text()
                == "4",
                'a plain digit string "4" shows 4',
            )
            page.context.close()

        def signed_out() -> None:
            # after sign-out: no bubbles of the last person, and no counts requests at all
            page = open_page("desktop", "light")
            page.goto(url)
            page.wait_for_selector("#ribbon [data-area=tickets] .bubble", timeout=30000)
            page.click("#state-pill")
            page.click("#conn button:has-text('Sign out')")
            page.wait_for_selector("#token-gate", state="visible", timeout=10000)
            report.expect(
                page.locator("#ribbon .bubble").count() == 0,
                "signed out: the last person's bubbles are gone",
            )
            asked: list[str] = []
            page.on("request", lambda r: asked.append(r.url) if "/counts" in r.url else None)
            page.wait_for_timeout(31000)  # two ticks of the 15 s timer
            report.expect(
                not asked, f"signed out: no counts request in 31 s with the sign-in page up ({len(asked)})"
            )
            page.context.close()

        try:
            sign_in()
        except Exception as error:  # nothing else can run without a page
            report.expect(False, f"signing in stopped: {str(error).splitlines()[0]}")
            browser.close()
            return report.problems
        for mode in modes:
            for scheme in ("light", "dark"):
                try:
                    look(mode, scheme)
                except Exception as error:  # a missing element is a finding
                    report.expect(False, f"{mode} {scheme} stopped: {str(error).splitlines()[0]}")
        try:
            backoff()
        except Exception as error:
            report.expect(False, f"backoff stopped: {str(error).splitlines()[0]}")
        for extra in (junk, signed_out):
            try:
                extra()
            except Exception as error:
                report.expect(False, f"{extra.__name__} stopped: {str(error).splitlines()[0]}")
        browser.close()
    return report.problems


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("url", nargs="?", default="")
    parser.add_argument("--home", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=Path("ui-check-out"))
    parser.add_argument("--modes", default=",".join(MODES))
    parser.add_argument("--chromium", default=os.environ.get("KDX_CHROMIUM", "/usr/bin/chromium"))
    args = parser.parse_args(argv)
    modes = [mode.strip() for mode in args.modes.split(",") if mode.strip()]
    if not modes or any(mode not in MODES for mode in modes):
        print(f"[!] --modes takes {', '.join(MODES)}", file=sys.stderr)
        return 2
    if not Path(args.chromium).exists():
        print(f"[!] no browser at {args.chromium}", file=sys.stderr)
        return 2
    temp, daemon, home, url = None, None, args.home, args.url
    try:
        if not url:
            temp = Path(tempfile.mkdtemp(prefix="kdx-ui-check-"))
            home = temp
            daemon, url = start_daemon(temp)
            if not wait_for(url, 90):
                print(f"[!] the daemon did not start; see {temp / 'daemon.log'}", file=sys.stderr)
                return 2
        problems = run(url, home, args.out, args.chromium, modes)
    finally:
        if daemon is not None:
            os.killpg(daemon.pid, signal.SIGTERM)
            try:
                daemon.wait(timeout=30)
            except subprocess.TimeoutExpired:  # a daemon that ignores SIGTERM is stopped for good
                os.killpg(daemon.pid, signal.SIGKILL)
                daemon.wait(timeout=10)
        if temp is not None:
            shutil.rmtree(temp, ignore_errors=True)
    print(f"[{'✓' if not problems else '✗'}] {len(problems)} problem(s); screenshots in {args.out}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
