"""Who says what: one state per source (an agent session, a build, a chat), and which one a lamp shows."""

from __future__ import annotations

import os
import sys
import time
from dataclasses import dataclass, field

PRIORITY = {"error": 5, "waiting": 5, "notice": 4, "busy": 3, "working": 2, "done": 1, "idle": 0}
DONE_FADES = 300.0  # seconds a "done" stays when nobody touches the lamp
DEFAULT_TTL = 30.0


@dataclass
class Source:
    name: str
    state: str
    since: float  # when this state began
    expires: float
    on: str | None = None  # fixed place, or None: by the layout
    n: int = 0  # helpers at work
    project: str = ""  # folder, for "one lamp per project"
    window: str = ""  # what a tap brings to the front
    kind: str = "other"  # claude, run, ci, ...
    acknowledged: bool = False
    pid: int = 0  # the program behind it; when it has ended, so has the state
    by: str = ""  # the helper that asked, when the state is "waiting"
    look: str = ""  # a protocol line instead of the state's own look (rules)
    first: float = field(default_factory=time.monotonic)  # for a stable order

    @property
    def rank(self) -> tuple[int, float]:
        """Higher wins; of two equal ones the newer."""
        base = 0 if self.acknowledged else PRIORITY.get(self.state, 0)
        return base, self.since


class Book:
    """All sources. Not locked: the daemon owns it."""

    def __init__(self) -> None:
        self.sources: dict[str, Source] = {}

    def put(self, name: str, state: str, ttl: float = DEFAULT_TTL, now: float | None = None, **more: object) -> Source:
        if state not in PRIORITY:
            from .errors import UsageError

            raise UsageError(f"unknown state {state!r}. There is: {', '.join(PRIORITY)}")
        now = time.monotonic() if now is None else now
        old = self.sources.get(name)
        if state == "done":
            ttl = min(ttl, DONE_FADES) if ttl != DEFAULT_TTL else DONE_FADES
        s = Source(name, state, now, now + ttl)
        if old:
            s.first = old.first
            s.on, s.project, s.window, s.kind, s.n, s.pid = old.on, old.project, old.window, old.kind, old.n, old.pid
            if old.state == state:  # a refresh: the picture and an acknowledgement stay
                s.since, s.acknowledged, s.look = old.since, old.acknowledged, old.look
        for key, value in more.items():
            if value is not None:
                setattr(s, key, value)
        self.sources[name] = s
        return s

    def drop(self, name: str) -> None:
        self.sources.pop(name, None)

    def expire(self, now: float) -> bool:
        old = [k for k, s in self.sources.items() if s.expires <= now]
        for k in old:
            del self.sources[k]
        return bool(old)

    def bury(self) -> bool:
        """Forget the states of programs that have ended without a word. A result stays to be seen."""
        dead = [k for k, s in self.sources.items() if s.pid and s.state not in ("done", "error") and not alive(s.pid)]
        for k in dead:
            del self.sources[k]
        return bool(dead)

    def next_expiry(self) -> float | None:
        return min((s.expires for s in self.sources.values()), default=None)

    @staticmethod
    def worst(sources: list[Source]) -> Source | None:
        return max(sources, key=lambda s: s.rank, default=None)


def alive(pid: int) -> bool:
    if sys.platform == "win32":
        return True  # os.kill would end it there
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        pass
    return True
