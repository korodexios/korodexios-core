"""The core is a general tool: it names no project built on it and no host it is built on.

The guarded words are the owner's project names and private network prefixes. They are kept
as SHA-256 digests, so this file does not spell out what it keeps out. A hit names the file
and the line, never the word. To guard one more word, add the digest of its lower-case,
hyphen-joined form (``sha256("some-name")``) or of an address's first three octets.
"""

from __future__ import annotations

import hashlib
import re
import subprocess
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

GUARDED = frozenset(
    {
        "9b2153df65c7cba8a514938e2d3254a32cc0e75f6d032572e45f2b6bb124c970",
        "d089fe34e2f54fb64087e9196c3efa68f6c3726b65c2e95ace66e111b391eefd",
        "5ecc07de57e17e46ae0ec5fca092340226026db9dafae6ba1419eeca0ed3d409",
        "f19461960c510551c3d7a5fb5fbfd594de90ee096b11f8dd55f73228b56a4660",
        "bb5e9f582026095daab24141e8d7c4ce4d985a30b0e6e1a7a815340539472f87",
        "48f667f420c8de07c840dac616ec74c1cdd307dc8801ff5418b0d12d5de31e57",
        "78193ef266c1e3c2ce4ea2a86d7fc87e8c52799653faaac8536533a1c9300f82",
        "5cac09c9f76214b8bac7d27880c154ad5a5ba1daf7be894d0b25dc67736c79d7",
        "61f5f0278abe3ce90e9735bddc65d8e61ab286142b16bb17152c97a6731a8389",
        "65d12d3ca2b0a7724ce85b6ac71632cc08e18ccc89394e78a0babcb9822bc296",
        "e1cdcded22f3bdc176b0b71e14ea55804bbb1c3a9e7a55d3a950417aa113484b",
        "0fef842c25b10b835d312918734f608afb949e4c25b6ebbaa69da551a1b991ef",
        "1475c1a7e2edbf0a3a49846c4bad18c51b1e3cf6ab5494ecc228696a695dc141",
        "4f97a5a30cdc7c24fd0f2806cc4e085673127da2c4f6fde74049a682b8c125f9",
        "61091bd615a3ccfd29a7a47f9755093e0bf594ba4e47244e6f1b3b03b1a29845",
        "527a46c1e84d9aac074c57a73c263e7a18df910ec86f2a8c44a79c4deb7cee54",
        "ab80b03eefb8b9271a766a6b27fab36ae39924b736397f56bbbe78f163d6bf86",
        "3c5f82c5e85e9d252c65dc4c65d3c2b6f8a9dc5f550df43e951bb27a654e3aa8",
    }
)

WORD = re.compile(r"[a-z0-9]+(?:[-_][a-z0-9]+)*")
ADDRESS = re.compile(r"\b(\d{1,3}\.\d{1,3}\.\d{1,3})\.\d{1,3}\b")
SKIPPED_DIRS = {
    ".git",
    ".venv",
    "venv",
    "build",
    "dist",
    "node_modules",
    "htmlcov",
    "var",
    "data",
    "__pycache__",
    ".mypy_cache",
    ".ruff_cache",
    ".pytest_cache",
}


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def candidates(line: str) -> Iterator[str]:
    """Yield every word, every hyphen-joined run of a compound word, and every /24 prefix."""
    lowered = line.lower()
    for match in WORD.finditer(lowered):
        parts = re.split(r"[-_]", match.group())
        for start in range(len(parts)):
            for end in range(start + 1, len(parts) + 1):
                yield "-".join(parts[start:end])
    for match in ADDRESS.finditer(lowered):
        yield match.group(1)


def shipped_files() -> list[Path]:
    """Return the tracked files, or every file outside build and cache folders without git."""
    try:
        listed = subprocess.run(
            ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True, timeout=30
        ).stdout.decode("utf-8")
    except (OSError, subprocess.SubprocessError):
        return [
            path
            for path in ROOT.rglob("*")
            if path.is_file() and not SKIPPED_DIRS.intersection(path.relative_to(ROOT).parts)
        ]
    return [ROOT / name for name in listed.split("\0") if name and (ROOT / name).is_file()]


def hits(path: Path) -> Iterator[str]:
    relative = path.relative_to(ROOT).as_posix()
    if any(_digest(word) in GUARDED for word in candidates(relative)):
        yield f"{relative}: the path"
    try:
        text = path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return
    for number, line in enumerate(text.splitlines(), start=1):
        if any(_digest(word) in GUARDED for word in candidates(line)):
            yield f"{relative}:{number}"


def test_the_core_names_no_downstream_project_and_no_private_host() -> None:
    found = [hit for path in shipped_files() for hit in hits(path)]
    assert not found, "a guarded name or address appears in:\n" + "\n".join(found)


def test_the_guard_finds_words_compounds_and_addresses() -> None:
    words = set(candidates("Seed kdx-one_two at 10.1.2.3, then 10.1.2."))
    assert {"seed", "kdx-one-two", "one-two", "kdx", "10.1.2"} <= words
    assert "10.1.2" in set(candidates("host 10.1.2.3"))
    assert not set(candidates("version 10.4.0")) & {"10.4.0"}
