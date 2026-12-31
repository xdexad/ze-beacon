"""Typed errors. Every error of this package is a BeaconError; exit_code is what the command line returns."""

from __future__ import annotations


class BeaconError(Exception):
    exit_code = 1


class Busy(BeaconError):
    """The lamp belongs to something more important."""

    exit_code = 1


class UsageError(BeaconError):
    """The request itself is wrong: a bad colour, an unknown option."""

    exit_code = 2


class NotFound(BeaconError):
    """No Beacon matches."""

    exit_code = 3


class AccessDenied(BeaconError):
    """The port exists but may not be opened."""

    exit_code = 4


class NotABeacon(BeaconError):
    """Something else answers on that port."""

    exit_code = 5


class Gone(BeaconError):
    """The Beacon was unplugged."""

    exit_code = 6


class Timeout(BeaconError):
    """No answer in time."""

    exit_code = 6


class CommandError(BeaconError):
    """The Beacon answered "err <code> <text>"."""

    exit_code = 7

    def __init__(self, code: int, text: str, line: str = "") -> None:
        super().__init__(f"{text} (error {code}{f', sent: {line}' if line else ''})")
        self.code = code
        self.text = text
        self.line = line
