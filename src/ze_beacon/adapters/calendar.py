"""Meetings from .ics files on this computer: a soft light some minutes before.

    [calendar]
    files = ["/home/me/work.ics"]
    before = "5m"

Only the times are used. Daily and weekly series are understood, others show their first date only."""

from __future__ import annotations

import datetime as dt
import time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..rules import seconds
from . import Adapter, Broken

LOOK = {"scene": "breathe", "color": "violet", "for": "1m"}
DAYS = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}


def _when(params: str, value: str) -> dt.datetime | None:
    if len(value) < 15:
        return None  # a whole day is no meeting
    t = dt.datetime.strptime(value[:15], "%Y%m%dT%H%M%S")
    if value.endswith("Z"):
        return t.replace(tzinfo=dt.timezone.utc)
    zone = next((p[5:].strip('"') for p in params.split(";") if p.startswith("TZID=")), "")
    try:
        return t.replace(tzinfo=ZoneInfo(zone)) if zone else t
    except (ZoneInfoNotFoundError, ValueError):
        return t  # names of Outlook. Without a zone it is the local time of its day, summer or winter


def meetings(text: str, begin: dt.datetime, end: dt.datetime) -> list[dt.datetime]:
    """Starts from begin (inclusive) to end (exclusive)."""
    out: list[dt.datetime] = []
    event: dict[str, Any] | None = None
    for line in text.replace("\r\n", "\n").replace("\n ", "").replace("\n\t", "").split("\n"):
        key, _, value = line.partition(":")
        name, _, params = key.partition(";")
        if line == "BEGIN:VEVENT":
            event = {"without": set()}
        elif event is None:
            continue
        elif line == "END:VEVENT":
            if event.get("start") and event.get("STATUS") != "CANCELLED":
                without = {t.astimezone() for t in event["without"]}
                out += [t for t in _series(event, begin, end) if t not in without]
            event = None
        elif name == "DTSTART":
            event["start"] = _when(params, value)
        elif name == "EXDATE":
            event["without"] |= {t for v in value.split(",") if (t := _when(params, v))}
        elif name in ("RRULE", "STATUS"):
            event[name] = value
    return sorted(out)


def _series(event: dict[str, Any], begin: dt.datetime, end: dt.datetime) -> list[dt.datetime]:
    start: dt.datetime = event["start"]
    rule = dict(p.split("=", 1) for p in event.get("RRULE", "").split(";") if "=" in p)
    if rule.get("FREQ") not in ("DAILY", "WEEKLY"):
        return [start.astimezone()] if begin <= start.astimezone() < end else []
    step = int(rule.get("INTERVAL", 1))
    days = {DAYS[d] for d in rule.get("BYDAY", "").split(",") if d in DAYS} or None
    if rule["FREQ"] == "WEEKLY":
        days = days or {start.weekday()}
    until = _when("", rule["UNTIL"]) if len(rule.get("UNTIL", "")) >= 15 else None
    left = int(rule.get("COUNT", 10**9))
    monday = start.date() - dt.timedelta(days=start.weekday())
    out = []
    t = start
    for _ in range(20000):
        real = t.astimezone()
        if real >= end or left <= 0 or (until and real > until.astimezone()):
            break
        turn = (t.date() - monday).days // 7 if rule["FREQ"] == "WEEKLY" else (t.date() - start.date()).days
        if turn % step == 0 and (days is None or t.weekday() in days):
            left -= 1
            if real >= begin:
                out.append(real)
        t += dt.timedelta(days=1)  # the same wall clock time, also when the clocks change
    return out


class Listener(Adapter):
    name = "calendar"

    def run(self) -> None:
        files = [Path(str(f)).expanduser() for f in self.settings.get("files", [])]
        if not files:
            raise Broken('needs files = ["/path/to/calendar.ics"]')
        before = dt.timedelta(seconds=seconds(self.settings.get("before", "5m")))
        seen = dt.datetime.now(dt.timezone.utc)
        while not self.stop.is_set():
            now = dt.datetime.now(dt.timezone.utc)
            missing = 0
            for f in files:
                try:
                    soon = meetings(f.read_text(encoding="utf-8", errors="replace"), seen + before, now + before)
                except (OSError, ValueError):
                    missing += 1
                    continue
                if soon:
                    self.daemon.event({"source": "calendar", "app": "Calendar", "name": "soon"}, LOOK)
            seen = now
            self.status = (
                f"{missing} files cannot be read" if missing else f"watching, last look {time.strftime('%H:%M')}"
            )
            self.stop.wait(20)
