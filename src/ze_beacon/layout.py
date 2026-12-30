"""Which source goes to which lamp. Chosen in config.toml:

[agents]
layout = "one"       # one lamp for everything, the most urgent state wins (default)
         "session"   # the first free lamp for each session
         "project"   # one lamp for each project folder
on = "desk"          # the lamps for this, default all
"""

from __future__ import annotations

from typing import Any

from .device import Beacon
from .fleet import Fleet
from .sources import Book, Source

LAYOUTS = ("one", "session", "project")


def assign(book: Book, boards: list[Beacon], fleet: Fleet, settings: dict[str, Any]) -> dict[str, Source]:
    agents = settings.get("agents", {})
    layout = agents.get("layout", "one")
    fixed: dict[str, list[Source]] = {}
    free: list[Source] = []
    for s in book.sources.values():
        if s.on:
            for b in _select(fleet, boards, s.on):
                fixed.setdefault(b.serial, []).append(s)
        else:
            free.append(s)
    lamps = _select(fleet, boards, agents["on"]) if agents.get("on") else boards
    if free and lamps:
        if layout == "one":
            for b in lamps:
                fixed.setdefault(b.serial, []).extend(free)
        else:
            for serial, sources in _one_each(free, lamps, layout).items():
                fixed.setdefault(serial, []).extend(sources)
    out = {}
    for serial, sources in fixed.items():
        worst = Book.worst(sources)
        if worst and not (worst.acknowledged and worst.state in ("done", "notice")):
            out[serial] = worst
    return out


def _one_each(free: list[Source], lamps: list[Beacon], layout: str) -> dict[str, list[Source]]:
    """Each session, or each project, gets a lamp of its own; when there are too many, the last lamp takes the rest."""
    groups: dict[str, list[Source]] = {}
    for s in sorted(free, key=lambda s: s.first):
        groups.setdefault(s.project or s.name if layout == "project" else s.name, []).append(s)
    out: dict[str, list[Source]] = {}
    for i, group in enumerate(groups.values()):
        lamp = lamps[min(i, len(lamps) - 1)]
        out.setdefault(lamp.serial, []).extend(group)
    return out


def _select(fleet: Fleet, boards: list[Beacon], on: str) -> list[Beacon]:
    from .errors import BeaconError

    try:
        chosen = fleet.select(on)
    except BeaconError:
        return []  # that lamp is not plugged in
    return [b for b in boards if b in chosen]
