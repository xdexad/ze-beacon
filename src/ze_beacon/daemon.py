"""The daemon: the only owner of the serial ports.

It keeps what every lamp should show and makes it so, whatever is plugged in, pulled out, or sent by a program that dies a
moment later."""

from __future__ import annotations

import contextlib
import itertools
import json
import logging
import math
import os
import signal
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from . import __version__, config, ipc, proto
from .device import Beacon
from .errors import BeaconError, Busy, CommandError, UsageError
from .fleet import MOVING, Fleet, Result, check_line, spread
from .rules import DEFAULT_FOR, EVENT_WORDS, Rule, Rules, usual_rule
from .service import Request, Service
from .sources import PRIORITY, Book, Source

log = logging.getLogger("beacon")

PROTECTED = ("newyear", "hold")  # no program takes a lamp from these
REFRESH = 10.0  # seconds between two heartbeats of a state
STATE_TTL = 30  # what the board gets: it falls back by itself when we are gone
ALIGN = 300.0  # seconds between two clock settings
PORTS = 1.0  # seconds between two looks at the ports


@dataclass
class Look:
    """What a user asked for, on one or many boards. Moving scenes run over all boards that share the same Look."""

    line: str
    moving: bool = field(init=False)

    def __post_init__(self) -> None:
        words = self.line.split()
        self.moving = len(words) > 1 and words[0] == "scene" and words[1] in MOVING


@dataclass
class Lamp:
    beacon: Beacon
    sent: str = ""
    sent_at: float = 0.0
    aligned: float = 0.0
    failures: int = 0
    dimmed: bool = False  # by the quiet hours


class Daemon(Service):
    def __init__(self, fleet: Fleet | None = None, settings: dict[str, Any] | None = None) -> None:
        super().__init__(fleet)
        self.settings = config.load() if settings is None else settings
        self.rules = Rules(self.settings)
        self.book = Book()
        self.normal_bright = self._kept_bright()  # serial -> what to go back to after the quiet hours
        self._dimming = threading.RLock()
        self._threads: list[threading.Thread] = []
        self.dark: set[str] = set()  # serials somebody has switched off: no program lights them
        self.dnd_until = 0.0
        self.seen: deque[Request] = deque(maxlen=100)  # events without any text, for the terminal app
        self.lamps: dict[str, Lamp] = {}  # by serial
        self.looks: dict[str, Look] = {}  # by serial; kept while a board is away
        self.live: dict[str, str] = {}  # serial -> who draws it by itself (a show, music, a script)
        self.shows: dict[str, threading.Event] = {}
        self.soft: set[str] = set()  # shows that let urgent states through
        self.urgent: set[str] = set()  # serials where one does so now
        self._drawn: dict[str, float] = {}
        self.adapters: dict[str, Any] = {}  # notifications, webhook, ...: things with close()
        self.on_touch: list[Callable[[Beacon, str], bool]] = []
        self.helpers: dict[str, set[str]] = {}
        self._heard: dict[str, float] = {}
        self._lock = threading.RLock()
        self._work = threading.Condition(self._lock)
        self._dirty = True
        self._stop = threading.Event()
        self._released_until = 0.0
        self._port_names: object = None
        self._engine: threading.Thread | None = None
        self._config_stamp = config.stamp()
        self.config_error = ""

    # -- life ---------------------------------------------------------------------------------------------------------
    def start(self) -> Daemon:
        from . import adapters

        adapters.sync(self)
        self._engine = threading.Thread(target=self._loop, name="engine", daemon=True)
        self._engine.start()
        return self

    def poke(self) -> None:
        with self._work:
            self._dirty = True
            self._work.notify_all()

    def _loop(self) -> None:
        next_ports = 0.0
        while not self._stop.is_set():
            now = time.monotonic()
            try:
                if now >= next_ports:
                    with self._lock:
                        self.book.bury()
                    self._ports(now)
                    self._config_file()
                    next_ports = now + PORTS
                self._apply()
            except Exception:  # the lamp must go on
                log.exception("engine")
            with self._work:
                if not self._dirty:
                    self._work.wait(max(0.01, next_ports - time.monotonic()))

    def _port_state(self) -> object:
        """Something cheap that changes when a port comes or goes. Asking the system for all details costs more."""
        from . import paths

        try:
            names = [n for n in os.listdir("/dev") if n.startswith(("ttyACM", "cu.usbmodem"))]
        except OSError:
            return object()  # Windows: always look
        sims = [str(p) for p in paths.sim_dir().glob("*/*")] if paths.sim_dir().is_dir() else []
        return sorted(names) + sorted(sims)

    def _ports(self, now: float) -> None:
        if now < self._released_until:
            return
        state = self._port_state()
        if state == self._port_names and not self.fleet.errors and not any(x.beacon.gone for x in self.lamps.values()):
            return
        self.fleet.refresh()
        self._port_names = state  # after it: when it fails, the next turn looks again
        with self._lock:
            here = {b.serial for b in self.fleet.boards}
            for serial in [s for s in self.lamps if s not in here]:
                log.info("gone: %s", self.lamps[serial].beacon.label)
                self.urgent.discard(serial)
                del self.lamps[serial]
                self._dirty = True
            # not only what refresh() has just opened: nothing that is open may stay without its Lamp
            new = [b for b in self.fleet.boards if b.serial not in self.lamps or self.lamps[b.serial].beacon is not b]
            for b in new:
                log.info("found: %s on %s", b.label, b.port.path)
                self.lamps[b.serial] = Lamp(b)
                self._dirty = True
        for b in new:
            with contextlib.suppress(BeaconError):
                b.command("events on")
                st = b.status()
                with self._lock:
                    if st.get("on") == "0":
                        self.dark.add(b.serial)
                    off = b.serial in self.dark and b.serial not in self.live
                if off:
                    b.command("off")  # it was switched off and then plugged in anew
                if b.serial in self.normal_bright and not self.rules.quiet_now():
                    self._dim(self.lamps[b.serial], False)  # a daemon that was killed at night has left it so

    def _config_file(self) -> None:
        """Read config.toml again when it was saved. A mistake in it is told and the old rules stay."""
        stamp = config.stamp()
        if stamp == self._config_stamp:
            return
        self._config_stamp = stamp
        try:
            self.op_reload({})
            log.info("configuration read again")
        except UsageError as e:
            self.config_error = str(e)
            log.error("the old configuration stays: %s", e)

    # -- what every lamp should show ----------------------------------------------------------------------------------
    def wanted(self) -> dict[str, str]:
        """serial -> protocol line, for all lamps that are not drawn by a show."""
        boards = [b for b in self.fleet.boards if b.serial in self.lamps]
        out: dict[str, str] = {}
        done: set[int] = set()
        for b in boards:
            look = self.looks.get(b.serial)
            if look is None:
                out[b.serial] = "clear"
            elif look.moving and id(look) not in done:
                done.add(id(look))
                out.update(spread([x for x in boards if self.looks.get(x.serial) is look], look.line))
            elif not look.moving:
                out[b.serial] = look.line
        urgent = set()
        for serial, source in self.assign(boards).items():
            out[serial] = self.source_line(source)
            if source.rank[0] >= PRIORITY["notice"] and self.live.get(serial) in self.soft:
                urgent.add(serial)
        for lamp in [self.lamps[s] for s in self.urgent - urgent if s in self.lamps]:
            lamp.sent = ""  # back to the program, and whatever comes after it is new
        self.urgent = urgent
        return {s: line for s, line in out.items() if (s not in self.live or s in urgent) and s not in self.dark}

    def _dim(self, lamp: Lamp, quiet: bool) -> None:
        """Quiet hours: less light, except for a show that somebody has started."""
        level = str(self.rules.quiet.level) if quiet and self.rules.quiet else None
        serial = lamp.beacon.serial
        with self._dimming, contextlib.suppress(BeaconError, KeyError):
            if time.monotonic() < self._released_until:
                return  # somebody else has the ports, and they were given away with the usual light
            if level is not None and serial not in self.live:
                if not lamp.dimmed:
                    if serial not in self.normal_bright:
                        self.normal_bright[serial] = lamp.beacon.status()["bright"]
                        self._keep_bright()
                    lamp.beacon.command(f"bright {level}")
                    lamp.dimmed = True
            elif serial in self.normal_bright:
                lamp.beacon.command(f"bright {self.normal_bright[serial]}")
                lamp.dimmed = False
                del self.normal_bright[serial]
                self._keep_bright()

    def _undim(self, b: Beacon) -> None:
        with self._dimming:
            if (normal := self.normal_bright.pop(b.serial, None)) is not None:
                b.command(f"bright {normal}")
                self._keep_bright()
            if lamp := self.lamps.get(b.serial):
                lamp.dimmed = False

    def _keep_bright(self) -> None:
        """On disk too: a daemon that is killed at night must not leave the lamps dim for good."""
        from . import paths

        with contextlib.suppress(OSError):
            path = paths.runtime_dir() / "bright.json"
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.normal_bright))
            tmp.replace(path)

    @staticmethod
    def _kept_bright() -> dict[str, str]:
        from . import paths

        try:
            data = json.loads((paths.runtime_dir() / "bright.json").read_text())
            return {str(k): str(int(v)) for k, v in data.items() if 0 <= int(v) <= 100}
        except (OSError, ValueError, AttributeError, TypeError):
            return {}

    def source_line(self, s: Source) -> str:
        if s.look:
            return s.look if " ttl=" in s.look else f"{s.look} ttl={STATE_TTL}"
        n = f" n={min(s.n, 5)}" if s.state == "working" and s.n else ""
        return f"state {s.state}{n} ttl={STATE_TTL}"

    def assign(self, boards: list[Beacon]) -> dict[str, Source]:
        """Which source each lamp shows. The layouts live in layout.py."""
        from .layout import assign

        return assign(self.book, boards, self.fleet, self.settings)

    def _apply(self) -> None:
        now = time.monotonic()
        with self._lock:
            self.book.expire(now)
            self._dirty = False
            if now < self._released_until:
                return
            lamps = list(self.lamps.values())
            jobs = []
            for serial, line in self.wanted().items():
                lamp = self.lamps[serial]
                again = " ttl=" in line and now - lamp.sent_at >= REFRESH
                if line != lamp.sent or again:
                    jobs.append((lamp, line))
        quiet = self.rules.quiet_now()
        for lamp in lamps:
            if quiet or lamp.beacon.serial in self.normal_bright:
                self._dim(lamp, quiet)
        if jobs:
            self.fleet._parallel(lambda job: self._put(*job), jobs)

    def _put(self, lamp: Lamp, line: str) -> None:
        now = time.monotonic()
        try:
            if "phase=" in line and (not lamp.aligned or now - lamp.aligned > ALIGN):
                from .fleet import clock_ms

                lamp.beacon.align(clock_ms)
                lamp.aligned = now
            lamp.beacon.command(line)
            lamp.sent, lamp.sent_at, lamp.failures = line, now, 0
        except BeaconError as e:
            lamp.failures += 1
            lamp.sent = "" if lamp.failures < 5 else line  # do not shout the same wrong line for ever
            lamp.sent_at = now
            log.warning("%s: %s", lamp.beacon.label, e)

    # -- finger -------------------------------------------------------------------------------------------------------
    def on_gone(self, beacon: Beacon) -> None:
        self.poke()

    def on_event(self, beacon: Beacon, text: str) -> None:
        super().on_event(beacon, text)
        if text.startswith("touch "):
            threading.Thread(target=self._touch, args=(beacon, text[6:]), daemon=True).start()  # not in the reader

    def _touch(self, beacon: Beacon, gesture: str) -> None:
        """A tap acknowledges what the lamp shows and brings its window to the front. It never approves anything."""
        for hook in self.on_touch:
            if hook(beacon, gesture):
                return
        with self._lock:
            if beacon.serial in self.live and beacon.serial not in self.urgent:
                return
            if beacon.serial in self.dark:  # nobody acknowledges what cannot be seen
                source, gesture = None, "double" if gesture in ("tap", "double") else gesture
            else:
                source = self.assign(self.fleet.boards).get(beacon.serial)
            if gesture == "tap" and source and source.state != "idle":
                window, source.acknowledged = source.window, True
                if source.state in ("done", "notice"):
                    self.book.drop(source.name)
            else:
                window = ""
                source = None
        if source is None:
            if gesture == "tap":
                self._next_scene(beacon)
            elif gesture == "double":
                self._switch([beacon], beacon.serial in self.dark)
        elif window:
            from .windows import raise_window

            raise_window(window)
        self.poke()

    def _switch(self, boards: list[Beacon], on: bool) -> list[Result]:
        with self._lock:
            for b in boards:
                (self.dark.discard if on else self.dark.add)(b.serial)
                if on and b.serial in self.lamps:
                    self.lamps[b.serial].sent = ""
        return self.fleet.each(boards, lambda b: b.command("on" if on else "off"))

    def _next_scene(self, beacon: Beacon) -> None:
        with contextlib.suppress(BeaconError):
            festive = beacon.command("scenes festive").split()
            now = beacon.status()["scene"].split(",")[0]
            i = festive.index(now) + 1 if now in festive else 0
            with self._lock:
                self.looks[beacon.serial] = Look(f"scene {festive[i % len(festive)]}")

    # -- shows: programs that draw by themselves ----------------------------------------------------------------------
    def begin_show(self, name: str, run: Callable[[list[str], threading.Event], None], on: str | None) -> list[str]:
        """run(serials, stop) draws in its own thread; the lamps belong to it until it ends or a newer show takes them."""
        serials = [b.serial for b in self.fleet.select(on)]
        self.end_show(name)
        stop = threading.Event()
        with self._lock:
            dark = [b for b in self.fleet.boards if b.serial in serials and b.serial in self.dark]
            looks = {b.serial: self.looks.get(b.serial) for b in dark}
            self.dark.difference_update(serials)
            before = {s: self.live[s] for s in serials if s in self.live}
            for s in serials:
                self.live[s] = name
            self._end_empty_shows()
            self.shows[name] = stop

        def body() -> None:
            try:
                self.fleet.each(dark, lambda b: b.command("on"))
                run(serials, stop)
            except Exception:
                log.exception("show %s", name)
            finally:
                self._show_over(name, stop)
                if name not in self.shows:  # what was dark before is dark again, unless something else shines now
                    with self._lock:
                        for s, who in before.items():  # a show that still runs gets its lamps back
                            if who in self.shows and s not in self.live:
                                self.live[s] = who
                        again = [
                            b for b in dark if b.serial not in self.live and self.looks.get(b.serial) is looks[b.serial]
                        ]
                    self._switch(again, False)

        thread = threading.Thread(target=body, name=f"show {name}", daemon=True)
        self._threads = [t for t in self._threads if t.is_alive()] + [thread]
        thread.start()
        return serials

    def _show_over(self, name: str, stop: threading.Event) -> None:
        with self._lock:
            if self.shows.get(name) is stop:
                del self.shows[name]
                self.soft.discard(name)
                self._drawn.pop(name, None)
                for s in [s for s, who in self.live.items() if who == name]:
                    del self.live[s]
                    if s in self.lamps:
                        self.lamps[s].sent = ""
        self.poke()

    def _end_empty_shows(self) -> None:
        """A show whose last lamp was taken has nothing left to do."""
        for name in set(self.shows) - set(self.live.values()):
            if name != "newyear":  # it may get its lamps back
                self.end_show(name)

    def end_show(self, name: str | None = None) -> list[str]:
        with self._lock:
            names = [name] if name else list(self.shows)
            stops = [(n, self.shows[n]) for n in names if n in self.shows]
        for n, stop in stops:
            stop.set()
            self._show_over(n, stop)
        return [n for n, _ in stops]

    def draw(self, name: str, lines: dict[str, str]) -> None:
        """One step of a show: a line per serial. Boards that are away or taken by someone else are left out."""
        with self._lock:
            jobs = [
                (self.lamps[s].beacon, line)
                for s, line in lines.items()
                if self.live.get(s) == name and s in self.lamps
            ]

        def one(job: tuple[Beacon, str]) -> None:
            with contextlib.suppress(BeaconError):
                job[0].command(job[1])

        self.fleet._parallel(one, jobs)

    # -- programs in other processes that draw: music, scripts, games ---------------------------------------------------
    def op_take(self, request: Request) -> Request:
        """The lamps belong to the program until it says "stop", or draws nothing for two seconds."""
        name = str(request["name"])[:60]
        with self._lock:
            boards = [b for b in self.fleet.select(request.get("on")) if self.live.get(b.serial) not in PROTECTED]
        if not boards:
            raise Busy("these lamps belong to a show that somebody has started. End it with: beacon stop")
        self._drawn[name] = time.monotonic() + 3  # time to begin

        def watch(_: list[str], stop: threading.Event) -> None:
            while not stop.wait(0.5) and time.monotonic() - self._drawn.get(name, 0) < 2:
                pass

        with self._lock:
            self.begin_show(name, watch, ",".join(b.serial for b in boards))
            if request.get("soft"):
                self.soft.add(name)
        self._drawn[name] = time.monotonic() + 3
        return {"lamps": [{"serial": b.serial, "name": b.label} for b in boards]}

    def op_draw(self, request: Request) -> Request:
        name = request["name"]
        with self._lock:
            ours = {s for s, who in self.live.items() if who == name}
            if ours:
                self._drawn[name] = max(self._drawn.get(name, 0), time.monotonic())
            jobs = []
            for serial, line in request["lines"].items():
                lamp = self.lamps.get(serial)
                if serial in ours and lamp and serial not in self.urgent:
                    jobs.append((lamp.beacon, check_line(line)))
        for beacon, line in jobs:
            beacon.post(line)  # a slow lamp loses pictures, it does not hold up the others
        return {"ours": len(ours)}

    # -- requests -----------------------------------------------------------------------------------------------------
    def op_version(self, _: Request) -> Request:
        return {"version": __version__, "daemon": True, "pid": os.getpid(), "shows": list(self.shows)}

    def op_list(self, request: Request) -> Request:
        reply = super().op_list(request)
        with self._lock:
            assigned = self.assign(self.fleet.boards)
            for row in reply["boards"]:
                s = assigned.get(row["serial"])
                row["source"] = s.name if s else None
                row["drawn_by"] = self.live.get(row["serial"])
        return reply

    def show(self, on: str | None, line: str) -> list[Result]:
        check_line(line)
        boards = self.fleet.select(on)
        words = line.split()
        if words[0] in ("on", "off"):
            results = self._switch(boards, words[0] == "on")
            self.poke()
            return results
        if " ttl=" in line:
            return self.fleet.each(boards, lambda b: b.command(line))
        # one board answers first, so that a wrong scene name is an error for the user and not a line in the log
        for b in boards:
            probe = self.fleet.each([b], lambda b: b.command(line))
            if isinstance(probe[0].error, CommandError):
                return probe
            if not probe[0].error:
                break  # else it was unplugged at this moment, or hangs: ask the next one
        look = None if line == "clear" else Look(line)
        with self._lock:
            for b in boards:  # a hand on the switch wins over a show, on these lamps
                self.live.pop(b.serial, None)
            for name in set(self.shows) - set(self.live.values()):
                self.end_show(name)
        with self._lock:
            for b in boards:
                if look is None:
                    self.looks.pop(b.serial, None)
                else:
                    self.looks[b.serial] = look
                self.dark.discard(b.serial)
                lamp = self.lamps.get(b.serial)
                if lamp and lamp.sent != line:
                    lamp.sent = ""
        self._apply()
        self.poke()
        return [Result(b) for b in boards]

    def op_state(self, request: Request) -> Request:
        name = str(request.get("source") or "cli")[:120]
        look = request.get("look")
        if look is not None:
            _check_look(look)
        with self._lock:
            old = self.book.sources.get(name)
            if (at := request.get("at")) is not None:  # events in the background may overtake each other
                if float(at) < self._heard.get(name, 0):
                    return {"results": []}
                self._heard[name] = float(at)
                if len(self._heard) > 500:
                    self._heard = dict(sorted(self._heard.items(), key=lambda x: x[1])[-250:])
            helpers = self._helpers(name, request)
            if helpers is not None:
                request = {**request, "n": helpers}
            if old and old.state == request.get("unless") and old.by != request.get("by"):
                return {"results": []}
            state = request.get("state")
            if state is None and "helper" in request:  # a helper came or went, the session itself says nothing new
                if old:
                    old.n = helpers or 0
            elif state in (None, "", "gone"):
                self.book.drop(name)
                self.helpers.pop(name, None)
            else:
                on, ttl = request.get("on"), min(max(_number(request.get("ttl") or 30), 1), 86400)
                if rule := self.rules.find({**request, "source": request.get("kind") or name, "name": name}):
                    if rule.nothing:
                        self.book.drop(name)
                        return {"results": []}
                    on, look = on or rule.on, look or rule.look or ""
                    ttl = min(ttl, rule.lasts or ttl)
                self.book.put(
                    name,
                    str(request["state"]),
                    ttl,
                    on=on,
                    n=request.get("n"),
                    project=request.get("project"),
                    window=request.get("window"),
                    kind=request.get("kind"),
                    look=look,
                    by=request.get("by"),
                    pid=_pid(request.get("pid")),
                )
        self.poke()
        return {"results": []}

    def quiet(self) -> bool:
        """Nobody wants to be called now: quiet hours or "do not disturb"."""
        return time.time() < self.dnd_until or self.rules.quiet_now()

    def event(self, event: Request, usual: Request | None = None) -> Rule | None:
        """Something happened: a notification, a call of the webhook, a mail. A rule says whether a lamp shows it; without
        one that fits it is "usual", the look an adapter brings along."""
        event = {k: str(v)[:80] for k, v in event.items() if k in EVENT_WORDS}  # whatever else comes along is not kept
        rule = self.rules.find(event)
        if rule is None and usual:
            rule = usual_rule(usual)
        held = bool(rule and not rule.always and self.quiet())
        self.seen.append(
            {"at": time.time(), "event": event, "rule": rule.number if rule else None, "quiet": held, "id": next(_ids)}
        )
        if not rule or rule.nothing or held:
            return None
        name = ":".join(str(event[k]) for k in ("source", "app", "name") if event.get(k))[:120]
        with self._lock:
            self.book.drop(name)
            self.book.put(
                name,
                rule.state or "notice",
                rule.lasts or DEFAULT_FOR,
                on=rule.on,
                kind=event.get("source"),
                look=rule.look,
            )
        self.poke()
        return rule

    def op_event(self, request: Request) -> Request:
        rule = self.event({"source": "event", **dict(request["event"])})
        return {"rule": rule.number if rule else None}

    def op_seen(self, request: Request) -> Request:
        after = int(request.get("after") or 0)
        return {"events": [e for e in self.seen if e["id"] > after]}

    def op_dnd(self, request: Request) -> Request:
        """seconds: do not disturb for so long; 0 ends it; nothing: only ask."""
        if (s := request.get("seconds")) is not None:
            self.dnd_until = time.time() + min(_number(s), 7 * 86400) if _number(s) > 0 else 0.0
        return {"dnd_until": self.dnd_until if self.dnd_until > time.time() else 0, "quiet": self.rules.quiet_now()}

    def op_adapters(self, _: Request) -> Request:
        return {"adapters": {k: a.status for k, a in self.adapters.items()}, "error": self.config_error}

    def _helpers(self, name: str, request: Request) -> int | None:
        """How many helpers a session has, by their ids: an event may be lost or come twice."""
        what = request.get("helpers")
        if what is None:
            return None
        ids = self.helpers.setdefault(name, set())
        if what == "add":
            ids.add(request["helper"])
        elif what == "remove":
            ids.discard(request["helper"])
        else:
            ids.clear()
        return len(ids)

    def op_sources(self, _: Request) -> Request:
        now = time.monotonic()
        with self._lock:
            return {
                "sources": [
                    {
                        "name": s.name,
                        "state": s.state,
                        "kind": s.kind,
                        "project": s.project,
                        "for": round(now - s.since),
                        "expires_in": round(s.expires - now),
                        "acknowledged": s.acknowledged,
                    }
                    for s in sorted(self.book.sources.values(), key=lambda s: s.rank, reverse=True)
                ]
            }

    def op_save(self, request: Request) -> Request:
        """The look the user chose is saved, not a state that happens to be shown."""

        def save(b: Beacon) -> str:
            look = self.looks.get(b.serial)
            with self._dimming:
                self._undim(b)  # the quiet hours are not to be saved
                if look:
                    b.command(look.line)
                reply = b.command("save")
            if lamp := self.lamps.get(b.serial):
                lamp.sent = ""
            return reply

        reply = self.report(self.fleet.each(self.fleet.select(request.get("on")), save))
        self.poke()
        return reply

    def op_identify(self, request: Request) -> Request:
        with self._lock:
            for b in self.fleet.select(request.get("on")):
                self.live.setdefault(b.serial, "identify")
        try:
            return super().op_identify(request)
        finally:
            with self._lock:
                for s in [s for s, who in self.live.items() if who == "identify"]:
                    del self.live[s]
                    if s in self.lamps:
                        self.lamps[s].sent = ""
            self.poke()

    def op_release(self, request: Request) -> Request:
        """Let go of the ports for a while: flashing needs them. seconds=0 takes them back."""
        seconds = min(max(_number(request.get("seconds", 0)), 0), 3600)
        with self._dimming:
            self._released_until = time.monotonic() + seconds if seconds else 0.0
        if seconds:
            self.fleet.each(self.fleet.boards, self._undim)
        with self._lock:
            self._port_names = None
            if seconds:
                self.lamps.clear()
                self.urgent.clear()
        if seconds:
            self.fleet.close()
        self.poke()
        return {}

    def op_newyear(self, request: Request) -> Request:
        from . import newyear

        plan = newyear.Plan.make(request.get("at") or "00:00", bool(request.get("rehearse")))
        run = newyear.Party(self, plan).run
        serials = self.begin_show("newyear", run, request.get("on"))
        return {"midnight": plan.midnight, "boards": len(serials), "from": plan.begin, "until": plan.end}

    def op_hold(self, request: Request) -> Request:
        """Keep the engine and the finger rules away from the lamps, while a command uses them by hand."""
        self.begin_show("hold", lambda _, stop: stop.wait(600) and None, request.get("on"))
        return {}

    def op_unhold(self, _: Request) -> Request:
        self.end_show("hold")
        return {}

    def op_stop(self, request: Request) -> Request:
        return {"stopped": self.end_show(request.get("show"))}

    def op_reload(self, _: Request) -> Request:
        from . import adapters

        settings = config.load()
        rules = Rules(settings)  # raises before anything has changed
        with self._lock:
            self.settings, self.rules, self.config_error = settings, rules, ""
            self._config_stamp = config.stamp()
            self.fleet.groups = config.groups()
            self.fleet.order = config.load_fleet()["order"]
        adapters.sync(self)
        self.poke()
        return {}

    def op_quit(self, _: Request) -> Request:
        threading.Timer(0.1, self._stop.set).start()
        return {}

    def wait(self) -> None:
        while not self._stop.wait(3600):
            pass

    def close(self) -> None:
        self._stop.set()
        drawn = set(self.live)
        self.end_show()
        for t in self._threads:
            if t is not threading.current_thread():
                t.join(1)
        for extra in self.adapters.values():
            with contextlib.suppress(Exception):
                extra.close()
        self.poke()
        if self._engine:
            self._engine.join(3)
        self.fleet.each(self.fleet.boards, self._undim)
        with contextlib.suppress(BeaconError):
            # no state and no picture of a show stays behind; a scene that somebody has chosen does
            boards = [b for b in self.fleet.boards if b.serial in self.lamps]
            looks = {s: x.line for s, x in self.looks.items() if not x.moving}
            shown = [b for b in boards if b.serial in drawn or b.serial in self.assign(boards)]
            self.fleet.each(
                [b for b in shown if b.serial not in self.dark], lambda b: b.command(looks.get(b.serial, "clear"))
            )
        self.fleet.close()


_ids = itertools.count(1)


def _number(value: object) -> float:
    x = float(value)  # type: ignore[arg-type]
    if not math.isfinite(x):
        raise UsageError(f"not a number: {value}")
    return x


def _pid(value: object) -> int | None:
    return value if isinstance(value, int) and value > 1 else None


def _check_look(look: object) -> None:
    if not isinstance(look, str) or look.split(" ")[0] not in ("scene", "state", "rgb"):
        raise UsageError("a look is a line that begins with scene, state or rgb")
    check_line(look)


def run(verbose: bool = False, on_ready: Callable[[Daemon], None] | None = None) -> int:
    """The program "beacon daemon"."""
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
    # only our own words: at this level other libraries write down what they send, tokens and messages too
    log.setLevel(logging.DEBUG if verbose else logging.INFO)
    if other := ipc.connect():
        other.close()
        raise UsageError("a daemon runs already. Stop it with: beacon daemon --stop")
    d = Daemon()
    server = ipc.Server(d.handle)
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: d._stop.set())
    d.start()
    log.info("daemon %s ready, socket %s", __version__, ipc.address())
    if on_ready:
        on_ready(d)
    try:
        d.wait()
    finally:
        server.close()
        d.close()
        log.info("daemon ended")
    return 0


__all__ = ["Daemon", "Look", "proto", "run"]
