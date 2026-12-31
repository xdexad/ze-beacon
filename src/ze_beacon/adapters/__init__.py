"""Things that listen for the daemon: desktop notifications, a webhook, chats, mail, the state of the computer.

An adapter is a class with start(), close() and "status", a short text for "beacon doctor" and the terminal app. It speaks to the
daemon by event() and op_state(). Nothing here keeps, logs or forwards the text of a message."""

from __future__ import annotations

import importlib
import json
import logging
import threading
import time
import urllib.error
import urllib.request
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ..daemon import Daemon

log = logging.getLogger("beacon.adapters")

# section of config.toml -> module here
KNOWN = {
    "notifications": "notifications",
    "webhook": "webhook",
    "laptop": "laptop",
    "onair": "onair",
    "watch": "watch",
    "github": "github",
    "calendar": "calendar",
    "program": "program",
    "telegram": "telegram",
    "matrix": "matrix",
    "slack": "slack",
    "discord": "discord",
    "imap": "mail",
    "mqtt": "mqtt",
}


class Adapter:
    """A thread that listens, and starts again after a failure, with longer and longer pauses."""

    name = "adapter"

    def __init__(self, daemon: Daemon, settings: Any) -> None:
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
            begin = time.monotonic()
            try:
                self.run()
            except Broken as e:
                self.status = f"off: {e}"
                log.warning("%s is off: %s", self.name, e)
                return
            except Exception as e:
                if self.stop.is_set():
                    return
                if time.monotonic() - begin > 120:
                    pause = 2.0  # it was well for a while: this is a new trouble
                # the text of a foreign error could hold a token or a message
                why = str(e) if isinstance(e, Trouble) else type(e).__name__
                self.status = f"trying again: {why}"
                log.warning("%s: %s, trying again in %d s", self.name, why, pause)
            self.stop.wait(pause)
            pause = min(pause * 2, 300)

    def run(self) -> None:
        """Listen until self.stop is set. Raise Broken when trying again makes no sense."""
        raise NotImplementedError

    def close(self) -> None:
        self.stop.set()


class Broken(Exception):
    """The text is for the user."""


class Trouble(Exception):
    """It may be better in a minute. The text is for the user and holds nothing private."""


def secret(name: str, settings: dict[str, Any]) -> str:
    """The token of an adapter. One in config.toml is refused: that file gets copied, shown and committed."""
    from .. import secret as store

    if any(k in settings for k in ("token", "password", "secret")):
        raise Broken(f"no token belongs into config.toml. Take it out and run: beacon secret set {name}")
    try:
        value = store.get(name)
    except store.Locked:
        raise Trouble("the keyring is locked") from None
    if value:
        return value
    raise Broken(f"no token. Run: beacon secret set {name}, or set {store.variable(name)}")


def fetch(url: str, headers: dict[str, str] | None = None, body: Any = None, timeout: float = 30) -> Any:
    """JSON over HTTPS. A refused token ends the adapter; no error text carries the address, a token may be in it."""
    data = json.dumps(body).encode() if body is not None else None
    head = {"User-Agent": "ze-beacon", "Content-Type": "application/json", **(headers or {})}
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data, head), timeout=timeout) as r:
            return json.loads(r.read(20_000_000))
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise Broken("the server refuses the token (HTTP 401)") from None
        raise Trouble(f"the server says HTTP {e.code}") from None
    except urllib.error.URLError:
        raise Trouble("the server is not reachable") from None


def wanted(daemon: Daemon) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for section in KNOWN:
        settings = daemon.settings.get(section)
        if isinstance(settings, list) or (isinstance(settings, dict) and settings.get("enabled", True)):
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
