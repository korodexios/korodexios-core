"""Lines for the log file only: a one-shot command's console shows its answer, not the chassis.

Every ``kdx`` command boots and stops a chassis. Its 'chassis prepared' and 'chassis stopped'
lines belong in the log file, but on the console of 'kdx status' or 'kdx init --help' they
are noise. Such a line goes to the ``<name>.quiet`` child logger; the console handler skips
it unless the log level is DEBUG (``-v``). The daemon logs 'chassis started' and 'chassis
stopped' on its ordinary logger, so the console of 'kdx run' still shows both.
"""

from __future__ import annotations

import logging

QUIET = "quiet"
"""Name of the child logger whose lines reach the log file but not the console."""


class ConsoleSkipsQuiet(logging.Filter):
    """Console filter: drop ``*.quiet`` records unless the logger runs at DEBUG."""

    def __init__(self, root: logging.Logger) -> None:
        super().__init__()
        self._root = root

    def filter(self, record: logging.LogRecord) -> bool:
        quiet = record.name.endswith(f".{QUIET}")
        return not quiet or self._root.level <= logging.DEBUG


__all__ = ["QUIET", "ConsoleSkipsQuiet"]
