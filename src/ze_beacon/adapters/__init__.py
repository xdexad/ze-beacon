"""Things that listen for the daemon: desktop notifications, a webhook, chats, mail, the state of the computer.

An adapter is a class with start(), close() and "status", a short text for "beacon doctor" and the terminal app. It speaks to the
daemon by event() and op_state(). Nothing here keeps, logs or forwards the text of a message."""

from __future__ import annotations

import importlib
import logging
import threading
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ..daemon import Daemon

log = logging.getLogger("beacon.adapters")

# section of config.toml -> module here
KNOWN = {"notifications": "notifications"}


class Adapter:
    """A thread that listens, and starts again after a failure, with longer and longer pauses."""

    name = "adapter"

    def __init__(self, daemon: Daemon, settings: dict[str, Any]) -> None:
        self.daemon = daemon
        self.settings = settings
        self.status = "starting"
        self.stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name=self.name, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def _loop(self) -> None:
        pause = 2.0
        while not self.stop.is_set():
            try:
                self.run()
                pause = 2.0
            except Broken as e:
                self.status = f"off: {e}"
                log.warning("%s is off: %s", self.name, e)
                return
            except Exception as e:
                if self.stop.is_set():
                    return
                self.status = f"trying again: {type(e).__name__}"  # an error text could hold a token or a message
                log.warning("%s: %s, trying again in %d s", self.name, type(e).__name__, pause)
            self.stop.wait(pause)
            pause = min(pause * 2, 300)

    def run(self) -> None:
        """Listen until self.stop is set. Raise Broken when trying again makes no sense."""
        raise NotImplementedError

    def close(self) -> None:
        self.stop.set()


class Broken(Exception):
    """The text is for the user."""


def wanted(daemon: Daemon) -> dict[str, dict[str, Any]]:
    out = {}
    for section in KNOWN:
        settings = daemon.settings.get(section)
        if isinstance(settings, dict) and settings.get("enabled", True):
            out[section] = settings
    if "notifications" not in daemon.settings and daemon.rules.uses("notification"):
        out["notifications"] = {}
    return out


def sync(daemon: Daemon) -> None:
    """Start and stop adapters so that they match the configuration."""
    want = wanted(daemon)
    for name, running in list(daemon.adapters.items()):
        if want.get(name) != running.settings:
            running.close()
            del daemon.adapters[name]
    for name, settings in want.items():
        if name not in daemon.adapters:
            module = importlib.import_module(f".{KNOWN[name]}", __name__)
            adapter = module.Listener(daemon, settings)
            daemon.adapters[name] = adapter
            adapter.start()
