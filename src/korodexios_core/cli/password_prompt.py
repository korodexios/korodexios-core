"""Ask for a new password in a terminal: two hidden prompts that must match, or one stdin line."""

from __future__ import annotations

import getpass
import sys

from ..kernel.passwords import PasswordError, check_strength
from ..kernel.users import UserError


def ask_new_password(stdin: bool) -> str:
    """Return a new password that passes the length rules.

    With *stdin* one line is read (its line end is cut, nothing else); otherwise the person is
    asked twice and both answers must match. Raises UserError, never printing the password.
    """
    if stdin:
        password = sys.stdin.readline().rstrip("\r\n")
        if not password:
            raise UserError("no password on stdin; send one line")
    else:
        password = getpass.getpass("New password: ")
        if getpass.getpass("Repeat the password: ") != password:
            raise UserError("the two passwords differ")
    try:
        return check_strength(password)
    except PasswordError as exc:
        raise UserError(str(exc)) from exc
