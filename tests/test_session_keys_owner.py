"""Owner sessions are keyed by data/owner.key; a user's by token and password."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from korodexios_core.kernel.owner_secret import owner_secret, shared_base
from korodexios_core.kernel.ui_session import caller_for, mint, signing_key
from korodexios_core.kernel.user_passwords import set_password
from korodexios_core.kernel.users import UserStore


def _server(tmp_path: Path, token: str, source: str) -> SimpleNamespace:
    return SimpleNamespace(
        users=UserStore(tmp_path / "users.json"), discovery_token=token, token_source=source
    )


def _owner_value(server: SimpleNamespace) -> str:
    return mint("owner", signing_key("owner", shared_base(server), server.users), 3600)


def test_an_owner_session_survives_a_new_ephemeral_token(tmp_path: Path) -> None:
    first, second = _server(tmp_path, "t1", "ephemeral"), _server(tmp_path, "t2", "ephemeral")
    value = _owner_value(first)
    caller = caller_for(value, shared_base(second), second.users)
    assert caller is not None and caller.role == "admin"


def test_a_changed_static_token_signs_the_owner_out(tmp_path: Path) -> None:
    first, second = _server(tmp_path, "t1", "static"), _server(tmp_path, "t2", "static")
    value = _owner_value(first)
    assert caller_for(value, shared_base(first), first.users) is not None
    assert caller_for(value, shared_base(second), second.users) is None


def test_a_new_password_signs_the_user_out_everywhere(tmp_path: Path) -> None:
    users = UserStore(tmp_path / "users.json")
    users.add("ana", "operator", password="first password 1")
    value = mint("ana", signing_key("ana", "", users), 3600)
    assert caller_for(value, "", users) is not None
    set_password(users, "ana", "second password 2")
    assert caller_for(value, "", users) is None


def test_a_rotated_token_signs_the_user_out(tmp_path: Path) -> None:
    users = UserStore(tmp_path / "users.json")
    users.add("ana", "operator")
    value = mint("ana", signing_key("ana", "", users), 3600)
    users.rotate("ana")
    assert caller_for(value, "", users) is None


def test_deleting_owner_key_signs_the_owner_out(tmp_path: Path) -> None:
    server = _server(tmp_path, "t1", "ephemeral")
    value = _owner_value(server)
    (tmp_path / "owner.key").unlink()
    assert caller_for(value, shared_base(server), server.users) is None
    assert len(owner_secret(server.users)) == 32


def test_without_a_store_the_secret_lives_with_the_process() -> None:
    assert owner_secret(None) == owner_secret(None)
