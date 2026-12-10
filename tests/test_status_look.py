"""People choose status colours, which states show as bubbles, and number or dot."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from korodexios_core.cli.entry import main
from korodexios_core.kernel.ui_prefs import PrefsError, PrefsStore, validate_prefs
from korodexios_core.modules.web_console.module import STATIC_DIR

from .test_ipc import base_args

LOCALES = Path(__file__).resolve().parents[1] / "src/korodexios_core/modules/web_console/locales"
ORANGE = "#b45309"  # readable on every built-in panel, light and dark


def states_of(prefs: dict) -> dict:
    return prefs["settings"].get("states", {})


def test_nothing_chosen_stores_nothing() -> None:
    assert validate_prefs({})["settings"] == {}
    assert validate_prefs({"settings": {"states": {}}})["settings"] == {}
    # the defaults are never stored: the core may change them later
    same = {"bubbles": ["error", "waiting", "warning", "running"], "bubble_style": "number"}
    assert validate_prefs({"settings": {"states": same}})["settings"] == {}


def test_a_colour_a_list_and_a_style_are_kept(tmp_path: Path) -> None:
    store = PrefsStore(tmp_path / "ui")
    wanted = {"colors": {"waiting": ORANGE}, "bubbles": ["error", "waiting"], "bubble_style": "dot"}
    prefs = store.patch("ann", {"settings": {"states": wanted}})
    assert states_of(prefs) == wanted
    assert store.load("bob")["settings"] == {}  # per person
    # a short colour is stored in full, in lower case; an empty list means no bubbles at all
    short = {"colors": {"done": "#B45"}, "bubbles": []}
    assert states_of(validate_prefs({"settings": {"states": short}})) == {
        "colors": {"done": "#bb4455"},
        "bubbles": [],
    }


def test_bubbles_come_back_in_severity_order_once() -> None:
    chosen = {"bubbles": ["running", "error", "running", "waiting"]}
    clean = validate_prefs({"settings": {"states": chosen}})
    assert states_of(clean)["bubbles"] == ["error", "waiting", "running"]


@pytest.mark.parametrize("state", ["ok", "done"])
def test_ok_and_done_never_become_bubbles(state: str) -> None:
    with pytest.raises(PrefsError, match=rf"{state}.*never.*bubble"):
        validate_prefs({"settings": {"states": {"bubbles": ["error", state]}}})


@pytest.mark.parametrize(
    "states",
    [
        {"bubbles": ["red"]},
        {"bubbles": "error"},
        {"bubbles": [1]},
        {"bubble_style": "square"},
        {"colors": {"loud": ORANGE}},
        {"colors": {"error": "red"}},
        {"colors": {"error": "#12345"}},
        {"colors": {"error": "#12345g"}},
        {"colors": {"error": "#b4530900"}},
        {"colors": {"error": 5}},
        {"colors": ["error"]},
        {"shape": "round"},
        "dots",
    ],
)
def test_anything_else_is_refused(states: object) -> None:
    with pytest.raises(PrefsError):
        validate_prefs({"settings": {"states": states}})


def test_a_colour_too_pale_or_too_dark_is_refused_with_the_ratio_and_scheme() -> None:
    with pytest.raises(PrefsError) as pale:
        validate_prefs({"settings": {"states": {"colors": {"warning": "#ffff00"}}}})
    text = str(pale.value)
    assert "warning" in text and "#ffff00" in text and "3:1" in text
    assert re.search(r"1\.\d+:1", text) and "light" in text  # the failing scheme and its ratio
    with pytest.raises(PrefsError) as dark:
        validate_prefs({"settings": {"states": {"colors": {"error": "#202020"}}}})
    assert "graphite" in str(dark.value) and re.search(r"1\.\d+:1", str(dark.value))


def test_the_terminal_twin_sets_shows_and_resets(project_root, capsys) -> None:
    base = [*base_args(project_root), "ui", "look", "--user", "t"]
    colours = f"waiting={ORANGE},done=#778"
    flags = ["--bubbles", "error,waiting", "--bubble-style", "dot", "--technical", "always"]
    assert main([*base, "--state-color", colours, *flags]) == 0
    capsys.readouterr()
    assert main([*base, "--json"]) == 0
    look = json.loads(capsys.readouterr().out)
    assert look["states"] == {
        "colors": {"waiting": ORANGE, "done": "#777788"},
        "bubbles": ["error", "waiting"],
        "bubble_style": "dot",
    }
    assert look["technical"] == "always"
    # one colour back to the default; the others stay
    assert main([*base, "--state-color", "waiting=none", "--technical", "fold"]) == 0
    capsys.readouterr()
    assert main([*base, "--json"]) == 0
    look = json.loads(capsys.readouterr().out)
    assert look["states"]["colors"] == {"done": "#777788"} and look["technical"] == "fold"
    assert main([*base, "--bubbles", "none"]) == 0
    capsys.readouterr()
    assert main([*base, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["states"]["bubbles"] == []
    assert main([*base, "--states-reset"]) == 0
    capsys.readouterr()
    assert main([*base, "--json"]) == 0
    look = json.loads(capsys.readouterr().out)
    assert look["states"] == {} and look["technical"] == "fold"


@pytest.mark.parametrize(
    ("flags", "words"),
    [
        (["--state-color", "warning=#ffff00"], ["warning", "3:1", "light"]),
        (["--state-color", "warning"], ["STATE=COLOUR"]),
        (["--state-color", "loud=#b45309"], ["loud"]),
        (["--bubbles", "error,done"], ["done", "bubble"]),
        (["--bubbles", "red"], ["red"]),
        (["--bubble-style", "square"], []),
    ],
)
def test_the_terminal_twin_refuses_with_a_reason(project_root, capsys, flags, words) -> None:
    code = None
    try:
        code = main([*base_args(project_root), "ui", "look", "--user", "r", *flags])
    except SystemExit as stop:  # argparse refuses a value outside the choices
        code = int(stop.code or 0)
    captured = capsys.readouterr()
    assert code != 0
    for word in words:
        assert word in captured.out + captured.err
    assert main([*base_args(project_root), "ui", "look", "--user", "r", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["states"] == {}  # nothing half-saved


def test_the_shell_applies_the_choice_and_keeps_bubble_text_readable() -> None:
    status = (STATIC_DIR / "shell-status.js").read_text(encoding="utf-8")
    assert "bubble_style" in status and "--state-" in status and "K.contrast" in status
    assert "bubble-ink" in (STATIC_DIR / "shell.css").read_text(encoding="utf-8")
    settings = (STATIC_DIR / "shell-settings.js").read_text(encoding="utf-8")
    for word in ("Reset to defaults", "look-state-", "bubble_style", "kdx ui look --state-color"):
        assert word in settings, word


def test_every_new_word_is_in_the_catalogues() -> None:
    settings = (STATIC_DIR / "shell-settings.js").read_text(encoding="utf-8")
    words = ("Status colours", "Reset to defaults", "Show as a bubble", "Bubbles show")
    pot = (LOCALES / "korodexios-web.pot").read_text(encoding="utf-8")
    for word in words:
        assert word in settings
        for catalogue in [LOCALES / "korodexios-web.pot", *LOCALES.glob("*/korodexios-web.po")]:
            assert f'msgid "{word}"' in catalogue.read_text(encoding="utf-8"), (catalogue, word)
    sk = (LOCALES / "sk/korodexios-web.po").read_text(encoding="utf-8")
    assert pot and 'msgid "Reset to defaults"\nmsgstr ""' not in sk
