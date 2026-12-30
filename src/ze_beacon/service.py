"""What a program can ask for.

The same requests work with and without the daemon: without it a Service talks straight to
the boards for the length of one command; the daemon is a Service that stays (daemon.py)."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

from . import __version__, config, proto
from .device import Beacon
from .errors import BeaconError, CommandError, UsageError
from .fleet import Fleet, Result, check_line, spread

Request = dict[str, Any]


def error_reply(e: BeaconError) -> Request:
    return {"ok": False, "error": str(e), "kind": type(e).__name__, "exit": e.exit_code}


class Service:
    """Requests are dictionaries with "op"; replies have "ok" and, for boards, "results"."""

    def __init__(self, fleet: Fleet | None = None) -> None:
        self.events: list[tuple[float, str, str]] = []
        self.event_seen = threading.Condition()
        self.fleet = fleet or Fleet(config.groups(), config.load_fleet()["order"])
        self.fleet.on_event = self.on_event
        self.fleet.on_gone = self.on_gone

    # -- events -------------------------------------------------------------------------------------------------------
    def on_event(self, beacon: Beacon, text: str) -> None:
        with self.event_seen:
            self.events.append((time.monotonic(), beacon.serial, text))
            del self.events[:-200]
            self.event_seen.notify_all()

    def on_gone(self, beacon: Beacon) -> None:
        pass

    # -- requests -----------------------------------------------------------------------------------------------------
    def handle(self, request: Request) -> Request:
        op = getattr(self, f"op_{request.get('op', '')}", None)
        try:
            if op is None:
                raise UsageError(f"unknown request {request.get('op')!r}")
            reply = op(request)
        except BeaconError as e:
            return error_reply(e)
        return {"ok": True, **(reply or {})}

    @staticmethod
    def report(results: list[Result]) -> Request:
        rows = [
            {
                "serial": r.beacon.serial,
                "name": r.beacon.label,
                "ok": r.error is None,
                "text": str(r.error or r.value or ""),
            }
            for r in results
        ]
        bad = next((r.error for r in results if r.error), None)
        if bad and all(r.error for r in results):
            return {**error_reply(bad), "results": rows}
        return {"results": rows}

    def op_version(self, _: Request) -> Request:
        return {"version": __version__, "daemon": False}

    def op_list(self, request: Request) -> Request:
        def look(b: Beacon) -> dict[str, str]:
            return b.status()

        boards = self.fleet.boards
        if request.get("on") not in (None, "all"):
            boards = self.fleet.select(request["on"])
        rows = []
        for i, r in enumerate(self.fleet.each(boards, look)):
            b = r.beacon
            row = {
                "index": i + 1,
                "name": b.label,
                "serial": b.serial,
                "port": b.port.path,
                "simulated": b.port.simulated,
                "fw": b.id.get("fw", ""),
                "hw": b.id.get("hw", ""),
                "build": b.id.get("build", ""),
                "groups": [g for g, m in self.fleet.groups.items() if any(self.fleet._is(b, w) for w in m)],
            }
            row.update({"error": str(r.error)} if r.error else {"status": r.value})
            rows.append(row)
        return {"boards": rows, "errors": {k: str(v) for k, v in self.fleet.errors.items()}}

    def op_send(self, request: Request) -> Request:
        """One protocol line as it is."""
        return self.report(self.fleet.send(request.get("on"), check_line(request["line"])))

    def show(self, on: str | None, line: str) -> list[Result]:
        boards = self.fleet.select(on)
        lines = spread(boards, check_line(line))
        if len(boards) > 1 and "phase=" in next(iter(lines.values())):
            self.fleet.align(boards)
        return self.fleet.each(boards, lambda b: b.command(lines[b.serial]))

    def op_show(self, request: Request) -> Request:
        """A look that stays: scene, rgb, clear."""
        return self.report(self.show(request.get("on"), request["line"]))

    def op_state(self, request: Request) -> Request:
        ttl = int(request.get("ttl") or 30)
        if request["state"] in (None, "", "gone"):
            return self.report(self.fleet.send(request.get("on"), "clear"))
        line = request.get("look") or f"state {request['state']}" + proto.params({"n": request.get("n") or None})
        line = check_line(f"{line} ttl={ttl}")
        return self.report(self.fleet.send(request.get("on"), line))

    def op_save(self, request: Request) -> Request:
        return self.report(self.fleet.send(request.get("on"), "save"))

    def op_name(self, request: Request) -> Request:
        name = proto.check_name(request["name"])
        boards = self.fleet.select(request["on"])
        if len(boards) != 1:
            raise UsageError(f"{request['on']!r} means {len(boards)} boards, a name belongs to one")
        if any(b.name == name and b is not boards[0] for b in self.fleet.boards):
            raise UsageError(f"another Beacon is called {name!r} already")
        return self.report(self.fleet.each(boards, lambda b: b.rename(name)))

    def op_identify(self, request: Request) -> Request:
        """Each board blinks its number: tens on the side in blue, ones on the tip in white."""
        boards = self.fleet.select(request.get("on"))
        place = {b.serial: i + 1 for i, b in enumerate(self.fleet.boards)}

        def blink(b: Beacon) -> str:
            tens, ones = divmod(place[b.serial], 10)
            for part, count, color in (("side", tens, "3060ff"), ("tip", ones, "ffffff")):
                for _ in range(count):
                    b.command(f"rgb {part} {color} 60")
                    time.sleep(0.25)
                    b.command(f"rgb {part} 000000 60")
                    time.sleep(0.25)
                time.sleep(0.5 if count else 0)
            b.command("clear")
            return str(place[b.serial])

        return self.report(self.fleet.each(boards, blink))

    def op_order(self, request: Request) -> Request:
        """Remember the order of the boards. Serials that are not named keep their place at the end."""
        data = config.load_fleet()
        rest = [s for s in data["order"] if s not in request["serials"]]
        data["order"] = list(request["serials"]) + rest
        path = config.save_fleet(data)
        self.fleet.order = data["order"]
        return {"file": str(path)}

    def op_group(self, request: Request) -> Request:
        data = config.load_fleet()
        name = proto.check_name(request["name"])
        if request.get("remove"):
            data["groups"].pop(name, None)
        else:
            data["groups"][name] = [b.serial for b in self.fleet.select(request["on"])]
        config.save_fleet(data)
        self.fleet.groups = config.groups()
        return {"groups": self.fleet.groups}

    def op_hold(self, request: Request) -> Request:
        return self.report(self.fleet.send(request.get("on"), "events on"))

    def op_unhold(self, request: Request) -> Request:
        return self.report(self.fleet.send(None, "clear"))

    def op_touches(self, request: Request) -> Request:
        """Wait for the next events. "after" is the cursor of the reply before; the first call gives a fresh one."""
        end = time.monotonic() + min(float(request.get("wait", 10)), 30)
        after = request.get("after")
        with self.event_seen:
            if after is None:
                return {"after": time.monotonic(), "events": []}
            while True:
                new = [e for e in self.events if e[0] > after]
                left = end - time.monotonic()
                if new or left <= 0:
                    events = [{"serial": s, "event": t} for _, s, t in new]
                    return {"after": new[-1][0] if new else after, "events": events}
                self.event_seen.wait(left)

    def close(self) -> None:
        self.fleet.close()


def fill_values(reply: Request) -> list[Request]:
    """The rows of a reply; raises when nothing worked."""
    if not reply.get("ok"):
        raise_error(reply)
    return reply.get("results", [])


def raise_error(reply: Request) -> None:
    from . import errors

    kind = getattr(errors, str(reply.get("kind")), BeaconError)
    if kind is CommandError:
        e: BeaconError = BeaconError(reply.get("error", ""))
        e.exit_code = CommandError.exit_code
        raise e
    raise kind(reply.get("error", "failed"))


Caller = Callable[[Request], Request]
