"""Hardening phase 5 (S6): 'backup plan|run --source/--dest' over the control plane stays
inside the project unless the caller is an admin."""

from __future__ import annotations

from pathlib import Path

import pytest

from korodexios_core.kernel.users import Caller, acting_as

from .test_ipc import ipc_chassis


@pytest.fixture
def chassis(project_root: Path):  # type: ignore[no-untyped-def]
    built = ipc_chassis(project_root)
    built.initialize()
    yield built
    built.shutdown()


@pytest.fixture
def outside(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("someone-elses")
    (folder / "id_ed25519").write_text("secret", encoding="utf-8")
    return folder


def test_an_operator_cannot_list_a_folder_outside_the_project(chassis, outside: Path) -> None:  # type: ignore[no-untyped-def]
    with acting_as(Caller("mallory", "operator", "user")):
        try:
            argv = ["--source", str(outside), "--json"]
            result = chassis.dispatch_rpc("backup plan", {"argv": argv})
        except PermissionError:
            return
    assert "id_ed25519" not in result["output"], "an operator listed a folder outside the project"
    pytest.fail("a plan of a folder outside the project was not refused")


def test_an_operator_cannot_aim_dest_outside_the_project(chassis, outside: Path) -> None:  # type: ignore[no-untyped-def]
    with acting_as(Caller("mallory", "operator", "user")), pytest.raises(PermissionError):
        chassis.dispatch_rpc("backup plan", {"argv": ["--dest", str(outside / "copy"), "--json"]})


def test_a_relative_climb_out_is_refused_too(chassis) -> None:  # type: ignore[no-untyped-def]
    with acting_as(Caller("mallory", "operator", "user")), pytest.raises(PermissionError):
        chassis.dispatch_rpc("backup plan", {"argv": ["--source", "../..", "--json"]})


def test_inside_the_project_and_admins_still_work(  # type: ignore[no-untyped-def]
    chassis, project_root: Path, outside: Path
) -> None:
    (project_root / "notes").mkdir(exist_ok=True)
    (project_root / "notes" / "a.txt").write_text("a", encoding="utf-8")
    with acting_as(Caller("mallory", "operator", "user")):
        result = chassis.dispatch_rpc("backup plan", {"argv": ["--source", "notes", "--json"]})
        assert "a.txt" in result["output"]
    with acting_as(Caller("carol", "admin", "user")):
        result = chassis.dispatch_rpc("backup plan", {"argv": ["--source", str(outside), "--json"]})
        assert "id_ed25519" in result["output"]
