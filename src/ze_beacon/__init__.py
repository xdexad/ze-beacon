"""ZE Beacon: find the lamps, talk to them, run many as one."""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

__version__ = "0.3.0"

_HOME = {
    "Beacon": "device",
    "Port": "device",
    "find_ports": "device",
    "Fleet": "fleet",
    **dict.fromkeys(
        ("AccessDenied", "BeaconError", "CommandError", "Gone", "NotABeacon", "NotFound", "Timeout", "UsageError"),
        "errors",
    ),
}
__all__ = [
    "AccessDenied",
    "Beacon",
    "BeaconError",
    "CommandError",
    "Fleet",
    "Gone",
    "NotABeacon",
    "NotFound",
    "Port",
    "Timeout",
    "UsageError",
    "find_ports",
]

if TYPE_CHECKING:
    from .device import Beacon, Port, find_ports
    from .errors import AccessDenied, BeaconError, CommandError, Gone, NotABeacon, NotFound, Timeout, UsageError
    from .fleet import Fleet


def __getattr__(name: str) -> Any:
    """Loaded when used: "beacon hook" has less than 100 ms and needs none of it."""
    if name in _HOME:
        return getattr(importlib.import_module(f".{_HOME[name]}", __name__), name)
    raise AttributeError(name)
