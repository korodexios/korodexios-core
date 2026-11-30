"""What a caller may say about one supervised child process."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Final, TypedDict

LOG_LEVELS: Final = ("debug", "info", "warning", "error", "critical")
TAIL_LINES: Final[int] = 200
"""How many trailing output lines of each stream a ProcessResult keeps."""


class JsonOptions(TypedDict, total=False):
    """Keyword options of ``run_json``."""

    timeout: float | None
    """Seconds before the child's whole process group is killed (``run_json``: 60)."""
    cwd: str | os.PathLike[str] | None
    env: Mapping[str, str] | None
    """Variables added to the inherited environment."""
    name: str
    stdin: str | None
    log_level: str | None
    """Level of the start, output and finish lines (default info); failures stay warnings."""


class ProcessOptions(JsonOptions, total=False):
    """Keyword options of ``run_process``."""

    check: bool
    """Raise ProcessError carrying the result for anything but a clean exit."""


class RunOptions(ProcessOptions, total=False):
    """Keyword options of ``ProcessSupervisor.run``."""

    tail_lines: int | None


@dataclass(slots=True)
class RunPlan:
    """The options of one run, checked and with defaults filled in."""

    timeout: float | None = None
    cwd: str | os.PathLike[str] | None = None
    env: Mapping[str, str] | None = None
    name: str = ""
    check: bool = False
    stdin: str | None = None
    tail_lines: int | None = TAIL_LINES
    log_level: str | None = None
    level: str = field(init=False, default="info")

    def __post_init__(self) -> None:
        if self.log_level is None:
            return
        self.level = str(self.log_level).strip().lower()
        if self.level not in LOG_LEVELS:
            allowed = ", ".join(LOG_LEVELS)
            raise ValueError(f"log_level {self.log_level!r} must be one of: {allowed}")
