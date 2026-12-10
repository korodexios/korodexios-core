"""One stored user and the reading of the users file; kept apart so the store stays small."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .user_names import validate_name, validate_role


@dataclass(frozen=True, slots=True)
class UserRecord:
    """One stored user; the token itself is never kept."""

    name: str
    role: str
    token_hash: str
    created_at: float
    enabled_at: float = 0.0
    """When 'kdx users enable' last woke the token: it counts as a use for the idle limit."""
    old_hash: str = ""
    old_until: float = 0.0
    """The token a rotation replaced keeps working until then (0: it stopped at once)."""
    password_hash: str = ""
    """The scrypt hash of the console password; empty when the user has none."""

    def as_dict(self, *, secret: bool = False) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "name": self.name,
            "role": self.role,
            "created_at": round(self.created_at, 3),
        }
        if self.enabled_at:
            payload["enabled_at"] = round(self.enabled_at, 3)
        if self.old_until:
            payload["old_until"] = round(self.old_until, 3)
        if not secret:
            payload["has_password"] = bool(self.password_hash)
        if secret:
            payload["token_sha256"] = self.token_hash
            if self.password_hash:
                payload["password_scrypt"] = self.password_hash
            if self.old_hash:
                payload["old_token_sha256"] = self.old_hash
        return payload


def parse_records(raw: Any) -> tuple[dict[str, UserRecord], int]:
    """Return (the usable users by name, how many entries could not be used).

    Anything unusable is counted, never dropped silently: a file that lost an admin's record
    must not look like a file that never had one. A name listed twice counts too.
    """
    items = raw.get("users", []) if isinstance(raw, dict) else None
    if not isinstance(items, list):
        return {}, 1
    users: dict[str, UserRecord] = {}
    skipped = 0
    for item in items:
        try:
            record = UserRecord(
                name=validate_name(item["name"]),
                role=validate_role(item["role"]),
                token_hash=str(item["token_sha256"]),
                created_at=float(item.get("created_at", 0.0)),
                enabled_at=float(item.get("enabled_at", 0.0)),
                old_hash=str(item.get("old_token_sha256", "")),
                old_until=float(item.get("old_until", 0.0)),
                password_hash=str(item.get("password_scrypt", "")),
            )
        except (KeyError, TypeError, ValueError, AttributeError):
            skipped += 1
            continue
        if record.name in users:  # a doubled name: the first record wins, the file is damaged
            skipped += 1
            continue
        users[record.name] = record
    return users, skipped


def damaged_message(path: Any, skipped: int) -> str:
    """Say which file holds unreadable records and how a person repairs it."""
    return (
        f"{path} holds {skipped} record(s) that cannot be read (a missing or bad field, or a "
        "name listed twice); nothing is written to it until you repair it by hand: give every "
        "record a name, a role (viewer, contributor, operator or admin) and token_sha256, list "
        "each name once, then try again"
    )
