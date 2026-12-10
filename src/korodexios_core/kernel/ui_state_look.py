"""A person's own status colours and bubbles: ``settings.states``, checked on the way in.

Stored as ``{"colors": {"waiting": "#b45309"}, "bubbles": ["error", "waiting"],
"bubble_style": "number" | "dot"}``. The core sets the defaults (the ``--state-*`` variables
in the shell's stylesheet, the four bubble states, numbers), and a default is never stored, so
the core may change it later. ``bubbles`` may list only the states that need a person
(:data:`BUBBLE_STATES`); an empty list means no bubbles at all. A colour must stand out from
the panel (3:1) of the theme the person uses, or of both a light and a dark theme when they
follow the system (or use a theme the daemon cannot see). The check runs when colours are saved
(:func:`check_contrast`), not when the file is read: switching theme later never breaks the file,
the browser simply shows the core's colour where the saved one would be too faint.
A state is never shown by colour alone: its icon stays whatever colour is chosen.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from .ui_personal import PrefsError, validate_settings
from .ui_states import STATES
from .ui_theme import BUILTIN, contrast_ratio

BUBBLE_STATES = ("error", "waiting", "warning", "running")
BUBBLE_STYLES = ("number", "dot")
STATE_KEYS = ("colors", "bubbles", "bubble_style")
MIN_CONTRAST = 3.0
_COLOUR = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")


def full_colour(value: Any, what: str) -> str:
    """Return *value* as ``#rrggbb`` in lower case; only ``#rgb`` and ``#rrggbb`` are colours."""
    if not isinstance(value, str) or not _COLOUR.match(value):
        raise PrefsError(f"{what} must be a colour like #b45309 or #b50 (not {value!r})")
    digits = value[1:].lower()
    return "#" + (digits if len(digits) == 6 else "".join(ch * 2 for ch in digits))


def schemes_in_use(theme: Any) -> tuple[str, ...]:
    """Return the built-in themes *theme* shows: its own, else a dark one and a light one."""
    return (str(theme),) if theme in BUILTIN else ("graphite", "light")


def contrast_problems(colour: str, schemes: tuple[str, ...]) -> list[str]:
    """Return one ``ratio:1 on the SCHEME panel`` clause for every scheme *colour* is lost on."""
    found = []
    for scheme in schemes:
        panel = BUILTIN[scheme]["panel"]
        ratio = contrast_ratio(colour, panel)
        if ratio < MIN_CONTRAST:
            found.append(f"{ratio:.2f}:1 on the {scheme} theme's panel ({panel})")
    return found


def check_contrast(settings: Mapping[str, Any]) -> None:
    """Refuse a state colour too faint on the theme(s) *settings* say the person uses."""
    schemes = schemes_in_use(settings.get("theme"))
    for state, colour in settings.get("states", {}).get("colors", {}).items():
        weak = contrast_problems(colour, schemes)
        if weak:
            raise PrefsError(
                f"settings.states.colors.{state}: {colour} is hard to see, contrast "
                f"{'; '.join(weak)}; at least {MIN_CONTRAST:.0f}:1 is needed on the theme you "
                "use (on a light and a dark one when you follow the system)"
            )


def _colors(value: Any) -> dict[str, str]:
    if not isinstance(value, Mapping):
        raise PrefsError("settings.states.colors must be an object of state: colour")
    clean: dict[str, str] = {}
    for state, colour in value.items():
        if state not in STATES:
            raise PrefsError(
                f"settings.states.colors: {state!r} is not a state; use {', '.join(STATES)}"
            )
        clean[str(state)] = full_colour(colour, f"settings.states.colors.{state}")
    return {state: clean[state] for state in STATES if state in clean}


def _bubbles(value: Any) -> list[str]:
    if not isinstance(value, list | tuple) or any(not isinstance(item, str) for item in value):
        raise PrefsError("settings.states.bubbles must be a list of states (an empty list: none)")
    for item in value:
        if item in ("ok", "done"):
            raise PrefsError(
                f"settings.states.bubbles: {item!r} never becomes a bubble; "
                f"use {', '.join(BUBBLE_STATES)}"
            )
        if item not in BUBBLE_STATES:
            raise PrefsError(
                f"settings.states.bubbles: {item!r} is not a state a bubble can show; "
                f"use {', '.join(BUBBLE_STATES)}"
            )
    return [state for state in BUBBLE_STATES if state in value]


def validate_states(value: Any) -> dict[str, Any]:
    """Return the clean ``settings.states`` (defaults left out), or raise :class:`PrefsError`."""
    if value in (None, {}):
        return {}
    if not isinstance(value, Mapping):
        raise PrefsError("settings.states must be an object")
    unknown = sorted(set(value) - set(STATE_KEYS))
    if unknown:
        raise PrefsError(
            f"settings.states: unknown key(s) {', '.join(unknown)}; use {', '.join(STATE_KEYS)}"
        )
    clean: dict[str, Any] = {}
    if value.get("colors"):
        clean["colors"] = _colors(value["colors"])
    if value.get("bubbles") is not None:
        bubbles = _bubbles(value["bubbles"])
        if bubbles != list(BUBBLE_STATES):
            clean["bubbles"] = bubbles
    style = value.get("bubble_style")
    if style not in (None, "", "number"):
        if style not in BUBBLE_STYLES:
            raise PrefsError(
                f"settings.states.bubble_style must be one of: {', '.join(BUBBLE_STYLES)}"
            )
        clean["bubble_style"] = style
    return clean


def validate_look(value: Any) -> dict[str, Any]:
    """Validate the whole ``settings`` section: the plain look settings and ``states``."""
    if not isinstance(value, Mapping) or "states" not in value:
        return validate_settings(value)
    clean: dict[str, Any] = validate_settings({k: v for k, v in value.items() if k != "states"})
    states = validate_states(value["states"])
    if states:
        clean["states"] = states
    return clean
