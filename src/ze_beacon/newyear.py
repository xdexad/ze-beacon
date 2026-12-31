"""New Year's Eve over all boards: an hour that warms up, a countdown in which one lamp goes out each second, fireworks
at midnight, then gold until the morning.

The plan is a function of the clock. Each step says what every lamp should show now, so a board that is pulled out and put
back simply joins in again, and a computer that was asleep wakes up in the right place."""

from __future__ import annotations

import datetime as dt
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from .errors import UsageError

COUNT = 15  # seconds of the countdown


class Stage(Protocol):
    def draw(self, name: str, lines: dict[str, str]) -> None: ...


@dataclass(frozen=True)
class Plan:
    """All times are seconds since 1970."""

    begin: float
    midnight: float
    burst: float  # the fireworks end
    end: float
    rehearsal: bool = False

    @classmethod
    def make(cls, at: str, rehearse: bool = False, now: float | None = None) -> Plan:
        now = time.time() if now is None else now
        if rehearse:  # one minute: 25 s of warming up, 15 s of countdown, 14 s of fireworks, 6 s of gold
            return cls(now, now + 25 + COUNT, now + 54, now + 60, True)
        m = re.fullmatch(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", at)
        if not m or int(m[1]) > 23 or int(m[2]) > 59 or int(m[3] or 0) > 59:
            raise UsageError(f"not a time: {at!r}. Use HH:MM")
        clock = {"hour": int(m[1]), "minute": int(m[2]), "second": int(m[3] or 0), "microsecond": 0}
        t = dt.datetime.fromtimestamp(now).replace(**clock)
        if t.timestamp() <= now and now - t.timestamp() > 6 * 3600:
            t += dt.timedelta(days=1)  # else: started late, the party is on
        morning = (t + dt.timedelta(hours=10)).replace(hour=7, minute=0, second=0)
        if morning <= t:
            morning = t + dt.timedelta(hours=7)
        return cls(now, t.timestamp(), t.timestamp() + 300, max(morning.timestamp(), t.timestamp() + 3600))

    def look(self, now: float, place: int, count: int) -> str:
        """The line for the lamp at this place (0..count-1) at this moment."""
        left = self.midnight - now
        if left > COUNT:
            hour = 25.0 if self.rehearsal else 3600.0
            warm = min(max(1 - (left - COUNT) / hour, 0), 1)  # 0 an hour before, 1 at the start of the countdown
            steps = 12
            k = int(warm * steps) / steps
            # from the quiet garland to a warm, bright, lively one
            return f"scene garland color={_mix('ff9a3c', 'ff7a18', k)} level={round(55 + 45 * k)} speed={round(80 + 60 * k)}"
        if left > 0:
            out = COUNT - left  # seconds since the countdown began
            # with 15 lamps one goes out each second; with another number they share the 15 seconds
            dark_at = (place + 1) * COUNT / count
            if out >= dark_at - 1e-6 and place < count - 1:
                return "scene solid color=000000"
            if place == count - 1:  # the last one beats
                return "scene heartbeat color=ffb020"
            return "scene solid color=ffb020 color2=ff7a18"
        if left > -1.2:
            return "rgb all fff0d0 80"  # all at once, then every lamp its own rockets
        if now < self.burst:
            return "scene fireworks speed=130"
        return "scene champagne color=ffa028"


def _mix(a: str, b: str, k: float) -> str:
    one = [int(a[i : i + 2], 16) for i in (0, 2, 4)]
    two = [int(b[i : i + 2], 16) for i in (0, 2, 4)]
    return "".join(f"{round(x + (y - x) * k):02x}" for x, y in zip(one, two, strict=True))


class Party:
    """Runs a plan on the lamps of the daemon."""

    REPEAT = 60.0  # seconds after which every lamp hears its look again, even if nothing changed

    def __init__(self, stage: Any, plan: Plan, clock: Callable[[], float] = time.time) -> None:
        self.stage = stage
        self.plan = plan
        self.clock = clock
        self._sent: dict[str, tuple[str, float, object]] = {}

    def step(self, serials: list[str], now: float) -> None:
        lamps = self.stage.lamps
        lines = {}
        for i, s in enumerate(serials):
            line = self.plan.look(now, i, len(serials))
            if self.stage.live.get(s) != "newyear":  # somebody has borrowed it
                self._sent.pop(s, None)
                continue
            beacon = lamps[s].beacon if s in lamps else None
            old = self._sent.get(s)
            if beacon is None:
                self._sent.pop(s, None)
            elif old is None or old[0] != line or old[2] is not beacon or now - old[1] > self.REPEAT:
                lines[s] = line
                self._sent[s] = (line, now, beacon)
        if lines:
            self.stage.draw("newyear", lines)

    def run(self, serials: list[str], stop: threading.Event) -> None:
        while (now := self.clock()) < self.plan.end:
            self.step(serials, now)
            left = self.plan.midnight - now
            # near midnight wake up exactly on the second
            wait = (left % 1 or 1) if -2 < left < COUNT + 2 else 0.25 if self.plan.rehearsal else 1.0
            if stop.wait(min(wait, 1.0) + 0.002):
                return
