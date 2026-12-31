"""The daemon with simulated boards that come and go."""

from __future__ import annotations

import datetime as dt
import threading
import time

import pytest

from ze_beacon import ipc, newyear
from ze_beacon.daemon import Daemon
from ze_beacon.proto import fields
from ze_beacon.sim import Rack, sim_serial


def until(what, seconds=6.0, why=""):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if what():
            return
        time.sleep(0.02)
    raise AssertionError(f"did not happen: {why}")


def shows(rack, i):
    """What virtual board number i (from 1) shows, asked past the serial port."""
    b = rack.boards[sim_serial(i)]
    with rack._lock:
        old = b.output()
        text = b.ask("status")
        b.input(b"")
        assert not old
    return fields(text)


@pytest.fixture
def world(own_world):
    with Rack(15) as rack:
        d = Daemon(settings={}).start()
        until(lambda: len(d.lamps) == 15, why="15 lamps")
        try:
            yield rack, d
        finally:
            d.close()


def scenes(rack, count=15):
    return [shows(rack, i)["scene"] for i in range(1, count + 1)]


def test_fifteen_boards_one_wave(world):
    rack, d = world
    assert d.handle({"op": "show", "line": "scene wave color=ff0000"})["ok"]
    until(lambda: all(s.startswith("wave") for s in scenes(rack)), why="wave")
    phases = [int(dict(p.split("=") for p in s.split(",")[1:]).get("phase", 0)) for s in scenes(rack)]
    # simulated names sort as text; every place is taken exactly once
    assert sorted(phases) == [i * 1000 // 15 for i in range(15)]


def test_a_board_that_comes_back_gets_its_look(world):
    rack, d = world
    d.handle({"op": "show", "line": "scene ocean"})
    d.handle({"op": "show", "on": "sim-3", "line": "scene embers"})
    rack.unplug(sim_serial(3))
    until(lambda: sim_serial(3) not in d.lamps, why="gone")
    assert len(d.handle({"op": "list"})["boards"]) == 14
    rack.plug(sim_serial(3))
    until(lambda: shows(rack, 3)["scene"] == "embers", why="embers again")
    assert shows(rack, 4)["scene"] == "ocean"


def test_all_boards_come_and_go(world):
    rack, d = world
    d.handle({"op": "show", "line": "scene aurora"})
    for turn in range(3):
        for i in range(1, 16, turn + 1):
            rack.unplug(sim_serial(i))
        for i in range(1, 16, turn + 1):
            rack.plug(sim_serial(i))
    until(lambda: len(d.lamps) == 15 and set(scenes(rack)) == {"aurora"}, 15, "all back in aurora")


def test_states_and_priorities(world):
    rack, d = world
    say = lambda source, state, **k: d.handle({"op": "state", "source": source, "state": state, "on": "sim-1", **k})  # noqa: E731
    say("a", "working", n=2)
    until(lambda: shows(rack, 1)["scene"] == "working,n=2", why="working")
    say("b", "done")
    time.sleep(0.3)
    assert shows(rack, 1)["scene"] == "working,n=2"
    say("c", "waiting")
    until(lambda: shows(rack, 1)["scene"] == "waiting", why="waiting wins")
    say("c", "gone")
    say("a", "gone")
    until(lambda: shows(rack, 1)["scene"] == "done", why="done is left")
    say("b", "gone")
    until(lambda: shows(rack, 1)["show"] == "base", why="nothing left")
    assert shows(rack, 2)["show"] == "base"


def test_a_source_that_stops_reporting(world):
    rack, d = world
    d.handle({"op": "state", "source": "x", "state": "working", "ttl": 1.5})
    until(lambda: shows(rack, 7)["scene"] == "working", why="working")
    until(lambda: shows(rack, 7)["show"] == "base", 5, "expired")
    assert d.handle({"op": "sources"})["sources"] == []


def test_tap_acknowledges_and_nothing_more(world):
    rack, d = world
    d.handle({"op": "state", "source": "agent", "state": "waiting", "ttl": 600, "on": "sim-2"})
    d.handle({"op": "state", "source": "agent2", "state": "working", "ttl": 600, "on": "sim-2"})
    until(lambda: shows(rack, 2)["scene"] == "waiting", why="waiting")
    rack.touch(sim_serial(2))
    until(lambda: shows(rack, 2)["scene"] == "working", why="acknowledged")
    s = {x["name"]: x for x in d.handle({"op": "sources"})["sources"]}
    assert s["agent"]["acknowledged"] and s["agent"]["state"] == "waiting"  # still waiting: a tap is no answer
    d.handle({"op": "state", "source": "agent", "state": "waiting", "ttl": 600})  # the same again does not wake it
    time.sleep(0.3)
    assert shows(rack, 2)["scene"] == "working"
    d.handle({"op": "state", "source": "agent", "state": "error", "ttl": 600})  # something new does
    until(lambda: shows(rack, 2)["scene"] == "error", why="error")


def test_tap_without_a_state_changes_the_scene(world):
    rack, _ = world
    rack.touch(sim_serial(5))
    until(lambda: shows(rack, 5)["scene"] == "garland", why="first scene")
    time.sleep(0.6)
    rack.touch(sim_serial(5))
    until(lambda: shows(rack, 5)["scene"] == "classic", why="next scene")
    assert shows(rack, 6)["show"] == "base"


@pytest.mark.parametrize("layout", ["session", "project"])
def test_one_lamp_each(world, layout):
    rack, d = world
    d.settings = {"agents": {"layout": layout, "on": "sim-1,sim-2,sim-3"}}
    for i, state in enumerate(["working", "waiting", "done", "error"]):
        d.handle({"op": "state", "source": f"s{i}", "state": state, "ttl": 100, "project": f"/p{i // 2}"})
        time.sleep(0.01)
    want = ["working", "waiting", "error"] if layout == "session" else ["waiting", "error", None]
    until(
        lambda: [shows(rack, i)["scene"] if shows(rack, i)["show"] == "state" else None for i in (1, 2, 3)] == want,
        why=str(want),
    )


def test_order_by_touch(world):
    rack, d = world
    order = [sim_serial(i) for i in (9, 2, 14, 1)]
    after = d.handle({"op": "touches"})["after"]
    d.handle({"op": "hold"})
    seen = []
    for s in order:
        rack.touch(s)
        until(lambda s=s: rack.boards[s].touch_raw < 500, why="finger")
        while s not in seen:
            reply = d.handle({"op": "touches", "after": after, "wait": 3})
            assert reply["events"]
            after = reply["after"]
            seen += [e["serial"] for e in reply["events"] if e["event"] == "touch down"]
    d.handle({"op": "unhold"})
    assert seen == order
    d.handle({"op": "order", "serials": seen})
    assert [b.serial for b in d.fleet.boards][:4] == order
    d.handle({"op": "show", "line": "scene chase"})
    until(lambda: "phase=66" in shows(rack, 2)["scene"], why="second place, second phase")


def test_wrong_requests(world):
    _, d = world
    for request in (
        {"op": "nothing"},
        {},
        {"op": "show", "line": "scene nope"},
        {"op": "show", "on": "nobody", "line": "scene ocean"},
        {"op": "show", "line": "scene ocean\nfactory"},
        {"op": "state", "source": "x", "state": "sleepy"},
        {"op": "name", "on": "all", "name": "x"},
        {"op": "newyear", "at": "25:00"},
    ):
        reply = d.handle(request)
        assert not reply["ok"] and reply["error"], request
    assert not d.looks


def test_socket(world):
    _, d = world
    server = ipc.Server(d.handle)
    try:
        assert ipc.address().stat().st_mode & 0o077 == 0
        a, b = ipc.connect(), ipc.connect()
        assert a.call({"op": "version"})["daemon"]
        assert len(b.call({"op": "list"})["boards"]) == 15
        a._file.write(b"this is no json\n")
        a._file.flush()
        assert b"bad request" in a._file.readline()
        assert a.call({"op": "version"})["ok"]  # the connection lives on
        a.close()
        b.close()
    finally:
        server.close()
    assert ipc.connect() is None


# ---------------------------------------------------------------- New Year
def at(text):
    return dt.datetime.fromisoformat(text).timestamp()


def test_plan_times():
    p = newyear.Plan.make("00:00", now=at("2026-12-31 18:00:00"))
    assert p.midnight == at("2027-01-01 00:00:00")
    assert p.end == at("2027-01-01 07:00:00")
    assert newyear.Plan.make("23:00", now=at("2026-12-31 18:00:00")).midnight == at("2026-12-31 23:00:00")
    r = newyear.Plan.make("00:00", rehearse=True, now=1000)
    assert r.end - r.begin == 60


def test_plan_looks():
    p = newyear.Plan.make("00:00", now=at("2026-12-31 18:00:00"))
    look = lambda left, i=0: p.look(p.midnight - left, i, 15)  # noqa: E731
    assert look(5000) == look(4000) != look(1800) != look(60)  # quiet, then warmer
    for second in range(15):  # one goes out each second
        dark = sum(look(15 - second - 0.001, i) == "scene solid color=000000" for i in range(15))
        assert dark == second
    assert {look(-0.1, i) for i in range(15)} == {"rgb all fff0d0 80"}
    assert look(-60).startswith("scene fireworks")
    assert look(-3600).startswith("scene champagne")


def test_rehearsal_survives_a_board_that_is_pulled_out(world):
    """The whole minute in a few seconds: the clock of the show runs faster."""
    rack, d = world
    real, speed = time.time(), 8.0
    clock = lambda: real + (time.time() - real) * speed  # noqa: E731
    plan = newyear.Plan.make("", True, now=real)
    seen: dict[str, set[str]] = {sim_serial(i): set() for i in range(1, 16)}
    party = newyear.Party(d, plan, clock)
    draw = d.draw

    def spy(name, lines):
        for s, line in lines.items():
            seen[s].add(line.split()[1])
        draw(name, lines)

    d.draw = spy
    stop = threading.Event()
    serials = d.begin_show("newyear", lambda s, stop: party.run(s, stop), None)
    assert len(serials) == 15
    until(lambda: clock() > plan.midnight - 8, 10, "countdown")
    rack.unplug(sim_serial(6))
    time.sleep(0.5)
    rack.plug(sim_serial(6))
    until(lambda: clock() > plan.midnight + 9, 10, "midnight")
    until(lambda: shows(rack, 6)["scene"].startswith("fireworks"), 1.5, "the board that was away celebrates, too")
    until(lambda: "newyear" not in d.shows, 10, "end")
    for s, looks in seen.items():
        assert {"garland", "fireworks", "champagne"} <= looks, s
    until(lambda: all(shows(rack, i)["show"] == "base" for i in range(1, 16)), why="back to normal")
    assert not stop.is_set()


def test_a_hand_on_the_switch_ends_the_show(world):
    rack, d = world
    later = time.strftime("%H:%M", time.localtime(time.time() + 7200))
    assert d.handle({"op": "newyear", "at": later})["boards"] == 15
    until(lambda: shows(rack, 1)["scene"].startswith("garland"), why="party")
    d.handle({"op": "show", "line": "scene snow"})
    until(lambda: set(scenes(rack)) == {"snow"}, why="snow")
    assert not d.shows


def test_a_board_that_vanishes_does_not_spoil_the_command(world, monkeypatch):
    """The first board is asked first; it may be pulled out in just that moment."""
    from ze_beacon.errors import Gone

    rack, d = world
    first = d.fleet.boards[0]
    monkeypatch.setattr(first, "command", lambda line: (_ for _ in ()).throw(Gone("unplugged")))
    assert d.handle({"op": "show", "line": "scene ocean"})["ok"]
    until(lambda: shows(rack, 5)["scene"] == "ocean", why="the others show it")
