"""Many Beacons as one: find them, address them by name, serial or group, keep them in order."""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

from .device import Beacon, Port, find_ports
from .errors import BeaconError, NotFound, UsageError

MOVING = ("wave", "chase", "rainbow")  # scenes that travel over the boards by their phase


@dataclass
class Result:
    beacon: Beacon
    value: Any = None
    error: BeaconError | None = None


def clock_ms() -> float:
    """The common clock of all scenes. It is the wall clock, so two computers in step give lamps in step."""
    return time.time() * 1000


def _natural(name: str) -> list[tuple[int, int, str]]:
    """tree-2 before tree-10."""
    return [(0, int(p), "") if p.isdigit() else (1, 0, p) for p in re.split(r"(\d+)", name) if p]


class Fleet:
    def __init__(
        self,
        groups: dict[str, list[str]] | None = None,
        order: list[str] | None = None,
        on_event: Callable[[Beacon, str], None] | None = None,
        on_gone: Callable[[Beacon], None] | None = None,
        ports: Callable[[], list[Port]] = find_ports,
    ) -> None:
        self.groups = groups or {}
        self.order = order or []
        self.on_event = on_event
        self.on_gone = on_gone
        self.find = ports
        self.errors: dict[str, BeaconError] = {}  # port -> why it could not be opened
        self._boards: dict[str, Beacon] = {}  # by port path
        self._lock = threading.RLock()

    # -- finding ------------------------------------------------------------------------------------------------------
    def refresh(self) -> list[Beacon]:
        """Open what is new, forget what is gone. Returns the new boards."""
        ports = {p.path: p for p in self.find()}
        with self._lock:
            for path, b in list(self._boards.items()):
                if b.gone or path not in ports or (ports[path].serial and ports[path].serial != b.serial):
                    b.close()
                    del self._boards[path]
            new = [p for path, p in ports.items() if path not in self._boards]
            self.errors = {k: v for k, v in self.errors.items() if k in ports}
        opened = []

        def open_one(port: Port) -> None:
            try:
                b = Beacon(port, self.on_event, self.on_gone)
            except BeaconError as e:
                self.errors[port.path] = e
                return
            except Exception as e:  # one strange port must not hide the others
                self.errors[port.path] = BeaconError(f"{port.path}: {type(e).__name__}: {e}")
                return
            with self._lock:
                self.errors.pop(port.path, None)
                self._boards[port.path] = b
                opened.append(b)

        self._parallel(open_one, new)
        return opened

    @staticmethod
    def _parallel(fn: Callable[[Any], Any], items: Iterable[Any]) -> list[Any]:
        items = list(items)
        if len(items) < 2:
            return [fn(i) for i in items]
        with ThreadPoolExecutor(max_workers=min(len(items), 32)) as pool:
            return list(pool.map(fn, items))

    @property
    def boards(self) -> list[Beacon]:
        """All boards, in the order of "beacon arrange", then by name."""
        place = {s: i for i, s in enumerate(self.order)}
        with self._lock:
            boards = [b for b in self._boards.values() if not b.gone]
        return sorted(
            boards, key=lambda b: (place.get(b.serial, len(place)), b.port.simulated, _natural(b.label), b.serial)
        )

    # -- addressing ---------------------------------------------------------------------------------------------------
    def select(self, on: str | None = None) -> list[Beacon]:
        """'all', a name, a serial or its beginning (4 characters or more), a group, or several with commas."""
        boards = self.boards
        if not boards:
            why = next(iter(self.errors.values()), None)
            raise why if why else NotFound("no Beacon found. Plug one in, or try: beacon sim --count 15")
        if on in (None, "", "all"):
            return boards
        chosen: list[Beacon] = []
        for word in (w.strip() for w in str(on).split(",")):
            hit = self._match(word, boards)
            if not hit:
                known = ", ".join(sorted({b.label for b in boards} | set(self.groups)))
                raise NotFound(f"no Beacon called {word!r}. There is: {known}")
            chosen += [b for b in hit if b not in chosen]
        return [b for b in boards if b in chosen]

    def _match(self, word: str, boards: list[Beacon]) -> list[Beacon]:
        if word in self.groups:
            members = self.groups[word]
            return [b for b in boards if any(self._is(b, m) for m in members)]
        return [b for b in boards if self._is(b, word)]

    @staticmethod
    def _is(b: Beacon, word: str) -> bool:
        return word in (b.name, b.label) or (len(word) >= 4 and b.serial.startswith(word.upper()))

    # -- doing --------------------------------------------------------------------------------------------------------
    def each(self, boards: Iterable[Beacon], do: Callable[[Beacon], Any]) -> list[Result]:
        """Run on all of them at the same time. One broken board does not stop the others."""

        def one(b: Beacon) -> Result:
            try:
                return Result(b, do(b))
            except BeaconError as e:
                return Result(b, error=e)

        return self._parallel(one, boards)

    def send(self, on: str | None, line: str) -> list[Result]:
        return self.each(self.select(on), lambda b: b.command(line))

    def align(self, boards: list[Beacon] | None = None) -> list[Result]:
        return self.each(boards if boards is not None else self.boards, lambda b: b.align(clock_ms))

    def close(self) -> None:
        with self._lock:
            boards, self._boards = list(self._boards.values()), {}
        self._parallel(lambda b: b.close(), boards)

    def __enter__(self) -> Fleet:
        self.refresh()
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


def spread(boards: list[Beacon], line: str) -> dict[str, str]:
    """The command of each board: moving scenes get a phase by place, so that the light runs along the boards."""
    words = line.split()
    if len(words) < 2 or words[0] != "scene" or words[1] not in MOVING or any(w.startswith("phase=") for w in words):
        return {b.serial: line for b in boards}
    n = max(len(boards), 1)
    return {b.serial: f"{line} phase={i * 1000 // n}" for i, b in enumerate(boards)}


def check_line(line: str) -> str:
    if "\n" in line or "\r" in line or not line.isascii() or len(line) > 160:
        raise UsageError("a command is one line of ASCII, 160 characters at most")
    return line
