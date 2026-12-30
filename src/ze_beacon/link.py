"""For programs that draw: a connection to the daemon, or a daemon of their own when none runs, and a stage of lamps."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Any

from . import ipc
from .errors import BeaconError, NotFound
from .service import raise_error


class Link:
    """Requests to the daemon. Without one it runs its own for as long as this program lives, so hooks and rules work too."""

    def __init__(self, settings: dict[str, Any] | None = None) -> None:
        self._own: Any = None
        self._server: Any = None
        self._local = threading.local()
        if (c := ipc.connect()) is None:
            from .daemon import Daemon

            self._own = Daemon(settings=settings).start()
            self._server = ipc.Server(self._own.handle)
        else:
            c.close()

    @property
    def own(self) -> bool:
        return self._own is not None

    def call(self, op: str, **request: Any) -> dict[str, Any]:
        message = {"op": op, **request}
        if self._own:
            reply = self._own.handle(message)
        else:
            client = getattr(self._local, "client", None) or ipc.connect()
            if client is None:
                raise BeaconError("the daemon has gone")
            self._local.client = client
            try:
                reply = client.call(message)
            except BeaconError:
                self._local.client = None
                raise
        if not reply.get("ok"):
            raise_error(reply)
        return reply

    def close(self) -> None:
        if self._server:
            self._server.close()
            self._own.close()

    def __enter__(self) -> Link:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


Color = tuple[float, float, float]  # red, green, blue as light, 0..1


def hex6(c: Color) -> str:
    return "".join(f"{round(255 * min(max(x, 0.0), 1.0)):02x}" for x in c)


@dataclass(frozen=True)
class Spot:
    serial: str
    name: str
    index: int


class Stage:
    """Lamps that this program draws by itself, up to 60 times a second.

    An agent that waits for the user, an error or a message still shows on them (urgent=True). Somebody who chooses a scene
    takes them away: then draw() returns False."""

    def __init__(self, link: Link, name: str, on: str | None = None, urgent: bool = True, wait: float = 5.0) -> None:
        self.link, self.name = link, name
        end = time.monotonic() + wait
        while True:
            try:
                rows = link.call("take", name=name, on=on, soft=urgent)["lamps"]
                break
            except NotFound:
                if time.monotonic() > end:
                    raise
                time.sleep(0.2)
        self.lamps = [Spot(r["serial"], r["name"], i) for i, r in enumerate(rows)]
        self._cursor = link.call("touches", after=None)["after"]

    def draw(self, colors: list[tuple[Color, Color]]) -> bool:
        """(tip, side) for each lamp, in the order of "beacon arrange"."""
        lines = {s.serial: f"frame {hex6(t)} {hex6(b)}" for s, (t, b) in zip(self.lamps, colors, strict=True)}
        return bool(self.link.call("draw", name=self.name, lines=lines)["ours"])

    def touches(self) -> list[tuple[Spot, str]]:
        """What fingers did since the last call: (lamp, 'down' 'up' 'tap' 'double' 'hold' 'release')."""
        reply = self.link.call("touches", after=self._cursor, wait=0)
        self._cursor = reply["after"]
        by = {s.serial: s for s in self.lamps}
        return [
            (by[e["serial"]], e["event"][6:])
            for e in reply["events"]
            if e["serial"] in by and e["event"][:6] == "touch "
        ]

    def leave(self) -> None:
        self.link.call("stop", show=self.name)
