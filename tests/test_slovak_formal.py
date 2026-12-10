"""Slovak speaks to the person formally (vy), in the terminal and in the browser."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

SOURCE = Path(__file__).resolve().parents[1] / "src" / "korodexios_core"
CATALOGUES = (
    SOURCE / "locales" / "sk" / "korodexios.po",
    SOURCE / "modules" / "web_console" / "locales" / "sk" / "korodexios-web.po",
)
# the informal (ty) forms a translation reached for so far; their formal twins end in -te / váš
INFORMAL = [
    "spusti",
    "pridaj",
    "pozri",
    "otvor",
    "vlož",
    "klikni",
    "zapni",
    "nastav",
    "zadaj",
    "použi",
    "skontroluj",
    "sleduj",
    "daj",
    "vyber",
    "potiahni",
    "zaostri",
    "napíš",
    "nainštaluj",
    "prepni",
    "zastav",
    "zapíš",
    "píš",
    "nájdi",
    "zvoľ",
    "tvoj",
    "tvoja",
    "tvoje",
    "chceš",
    "budeš",
    "uvidíš",
]
WORD = re.compile(r"\b(" + "|".join(INFORMAL) + r")\b", re.IGNORECASE)


def _translations(path: Path) -> list[str]:
    return re.findall(r'^msgstr "(.*)"$', path.read_text(encoding="utf-8"), re.MULTILINE)


@pytest.mark.parametrize("path", CATALOGUES, ids=lambda path: path.name)
def test_slovak_addresses_the_person_formally(path: Path) -> None:
    informal = [text for text in _translations(path) if WORD.search(text)]
    assert informal == []
