"""One status vocabulary: the six state words and the maps that use them."""

from __future__ import annotations

import pytest

from korodexios_core.kernel.ui_states import SEVERITY, STATES, states_map
from korodexios_core.kernel.ui_tree import TreeError, node

from .test_ui_extras import messages, one
from .test_ui_manifest import panel_of


class _Build:
    def __init__(self) -> None:
        self.issues: list[str] = []

    def issue(self, message: str, ident: str = "") -> None:
        self.issues.append(message)


def test_the_six_words_are_in_severity_order() -> None:
    assert STATES == ("error", "waiting", "warning", "running", "ok", "done")
    assert SEVERITY == {"error": 0, "waiting": 1, "warning": 2, "running": 3, "ok": 4, "done": 5}


def test_a_map_keeps_known_states_and_reports_an_unknown_one_with_the_closest() -> None:
    build = _Build()
    found = states_map({"pending": "waiting", "failed": "error", "x": "warnin"}, build, "jobs")
    assert found == {"pending": "waiting", "failed": "error"}
    assert len(build.issues) == 1
    assert "state 'warnin' for 'x'" in build.issues[0]
    assert "did you mean 'warning'?" in build.issues[0]


def test_an_unknown_state_without_a_close_word_lists_the_six() -> None:
    build = _Build()
    assert states_map({"x": "loud"}, build, "jobs") == {}
    assert ", ".join(STATES) in build.issues[0]


def test_something_else_than_a_table_is_no_map() -> None:
    assert states_map(None, _Build(), "x") == {}
    assert states_map(["ok"], _Build(), "x") == {}


def test_the_old_key_tones_is_reported_as_unknown_with_the_hint_states() -> None:
    _panel, problems = panel_of(
        {
            "id": "jobs",
            "type": "table",
            "source": "/api/v1/queue",
            "path": "tasks",
            "columns": [{"key": "state", "kind": "chip", "tones": {"done": "ok"}}],
        }
    )
    assert any("'tones'" in text and "did you mean 'states'?" in text for text in problems)
    card = one(
        cards=[
            {
                "id": "overdue",
                "label": "x",
                "source": "/api/v1/library/stats",
                "path": "overdue",
                "tones": {"0": "ok"},
            }
        ]
    )
    assert any("'tones'" in m and "did you mean 'states'?" in m for m in messages(card))


def test_a_tree_node_takes_a_state_word() -> None:
    assert node("a", "x", state="warning")["state"] == "warning"
    with pytest.raises(TreeError, match="state 'purple'"):
        node("a", "x", state="purple")
