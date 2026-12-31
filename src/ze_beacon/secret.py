"""Tokens and passwords: from the environment or the keyring of the system, never from a file of ours and never shown."""

from __future__ import annotations

import os
from typing import Any

from .errors import BeaconError, UsageError

SERVICE = "ze-beacon"
NAMES = ("webhook", "telegram", "slack", "discord", "matrix", "imap", "mqtt")


class Locked(BeaconError):
    """Ask again later."""


def variable(name: str) -> str:
    return f"BEACON_{name.upper()}_TOKEN"


def _keyring() -> Any:
    try:
        import keyring
    except ImportError:
        return None
    return keyring


def get(name: str) -> str | None:
    if value := os.environ.get(variable(name)):
        return value
    if ring := _keyring():
        try:
            return ring.get_password(SERVICE, name)
        except Exception as e:
            if type(e).__name__ == "NoKeyringError":
                return None
            raise Locked("the keyring is locked or does not answer") from None
    return None


def put(name: str, value: str | None) -> None:
    """None takes it out."""
    if name not in NAMES:
        raise UsageError(f"no secret {name!r}. There is: {', '.join(NAMES)}")
    ring = _keyring()
    if ring is None:
        raise UsageError("needs keyring: pip install 'ze-beacon[secrets]'. Or set " + variable(name))
    try:
        if value is None:
            ring.delete_password(SERVICE, name)
        else:
            ring.set_password(SERVICE, name, value)
    except Exception as e:
        raise UsageError(f"the keyring says no ({type(e).__name__}). Or set {variable(name)}") from None
