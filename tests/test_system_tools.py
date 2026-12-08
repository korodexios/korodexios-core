"""Windows system programs are started by their full path, never by a bare name."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

import korodexios_core
from korodexios_core.system_tools import windows_tool

SOURCE = Path(korodexios_core.__file__).parent
BARE = re.compile(r"""(?<!windows_tool)[\[(]\s*["'](taskkill|icacls|schtasks)["']""")


def test_a_tool_lives_in_system32(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SYSTEMROOT", r"D:\Win")
    assert windows_tool("taskkill") == r"D:\Win\System32\taskkill.exe"
    monkeypatch.delenv("SYSTEMROOT")
    monkeypatch.delenv("WINDIR", raising=False)
    assert windows_tool("icacls") == r"C:\Windows\System32\icacls.exe"


def test_no_windows_tool_is_started_by_a_bare_name() -> None:
    found = [
        f"{path.relative_to(SOURCE)}:{number}"
        for path in SOURCE.rglob("*.py")
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if BARE.search(line)
    ]
    assert not found, f"a bare name would run a program from the current folder: {found}"
