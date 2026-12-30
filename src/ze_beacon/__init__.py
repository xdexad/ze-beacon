"""ZE Beacon: find the lamps, talk to them, run many as one."""

from .device import Beacon, Port, find_ports
from .errors import AccessDenied, BeaconError, CommandError, Gone, NotABeacon, NotFound, Timeout, UsageError
from .fleet import Fleet

__version__ = "0.1.0"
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
