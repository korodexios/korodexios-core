"""Keep secrets that ride in a query string out of request log lines."""

from __future__ import annotations

import re
from typing import Final

_SECRET: Final[re.Pattern[str]] = re.compile(
    r"([?&;][^=&;\s]*(?:password|token|code|key|secret)[^=&;\s]*=)[^&;\s]*", re.IGNORECASE
)


def redacted(text: str) -> str:
    """Return *text* with the value of every sensitive query parameter replaced by ``***``."""
    return _SECRET.sub(r"\1***", str(text))
