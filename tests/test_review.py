"""What a second pair of eyes has found. Each of these went wrong once."""

from __future__ import annotations

import datetime as dt
import json
import logging
import subprocess
import sys
import threading
import time

import pytest
from test_adapters import Box, http, running, tokens  # noqa: F401
from test_daemon import shows, until
from test_play import BEACON, served  # noqa: F401

from ze_beacon import hook_install, newyear
from ze_beacon.adapters import calendar, mqtt, watch
from ze_beacon.config import tomllib
from ze_beacon.daemon import Daemon
from ze_beacon.device import Beacon
from ze_beacon.errors import BeaconError, Busy, UsageError
from ze_beacon.link import Link, Stage
from ze_beacon.rules import Rules
from ze_beacon.sim import Rack, sim_serial

QUIET = Rules(tomllib.loads("[quiet]\nfrom='00:00'\nto='23:59'\nlevel=5"))
RED = ((1.0, 0.0, 0.0), (1.0, 0.0, 0.0))


def test_flashing_while_a_program_draws_and_an_agent_waits(served):  # noqa: F811
    rack, d = served
    with Link() as link:
        Stage(link, "test", None).draw([RED] * 3)
        d.handle({"op": "state", "source": "a", "state": "waiting", "ttl": 600})
        until(lambda: d.urgent, why="urgent")
        d.handle({"op": "release", "seconds": 60})
        rack.unplug(sim_serial(1))
        d.handle({"op": "release", "seconds": 0})
        until(lambda: len(d.lamps) == 2, why="two are back")
        d.handle({"op": "state", "source": "b", "state": "error", "ttl": 600})
        until(lambda: shows(rack, 2)["scene"].startswith("error"), why="the engine lives")


def test_no_program_takes_lamps_from_the_new_year_show(served):  # noqa: F811
    rack, d = served
    d.handle({"op": "newyear", "rehearse": True})
    with Link() as link:
        with pytest.raises(Busy):
            Stage(link, "music", None)
        assert d.shows and set(d.live.values()) == {"newyear"}
        d.handle({"op": "show", "line": "scene ocean", "on": "sim-1"})  # one lamp by hand; the others go on
        assert sorted(d.live) == [sim_serial(2), sim_serial(3)] and "newyear" in d.shows
        stage = Stage(link, "music", None)
        assert [s.serial for s in stage.lamps] == [sim_serial(1)]
    d.handle({"op": "hold"})  # "beacon arrange" in the middle of the show
    d.handle({"op": "unhold"})
    until(lambda: d.live.get(sim_serial(2)) == "newyear", why="given back")
    until(lambda: shows(rack, 2)["scene"].startswith("garland"), why="the show again")


def test_one_bad_port_does_not_hide_the_others(own_world, monkeypatch):
    real = Beacon.__init__

    def init(self, port, *a, **k):
        if port.serial == sim_serial(2):
            raise RuntimeError("a surprise")
        real(self, port, *a, **k)

    with Rack(3) as rack:
        monkeypatch.setattr(Beacon, "__init__", init)
        d = Daemon(settings={}).start()
        until(lambda: d.fleet.boards, why="some are open")
        monkeypatch.setattr(Beacon, "__init__", real)
        until(lambda: len(d.lamps) == 3, why="all have a lamp in the end")
        d.handle({"op": "state", "source": "b", "state": "error"})
        until(lambda: all(shows(rack, i)["scene"].startswith("error") for i in (1, 2, 3)), why="driven")
        d.close()


def test_quiet_brightness_survives_flashing_and_a_killed_daemon(served):  # noqa: F811
    rack, d = served
    normal, d.rules = d.rules, QUIET
    d.poke()
    until(lambda: shows(rack, 1)["bright"] == "5", why="dim")
    d.handle({"op": "release", "seconds": 60})
    assert shows(rack, 1)["bright"] == "100"
    d.handle({"op": "release", "seconds": 0})
    until(lambda: shows(rack, 1)["bright"] == "5", why="dim again")
    assert Daemon._kept_bright()[sim_serial(1)] == "100"  # what the next daemon finds when this one is killed
    d.normal_bright = Daemon._kept_bright()
    d.lamps[sim_serial(1)].dimmed = False
    d.rules = normal
    d.poke()
    until(lambda: shows(rack, 1)["bright"] == "100", why="as before")
    assert Daemon._kept_bright() == {}


def test_only_words_for_rules_are_kept(served):  # noqa: F811
    _, d = served
    d.handle({"op": "event", "event": {"source": "x", "message": "PRIVATE", "app": "y"}})
    assert "PRIVATE" not in json.dumps(d.handle({"op": "seen"}))
    with pytest.raises(UsageError, match="unknown key 'text'"):
        Rules(tomllib.loads("[[rule]]\nwhen={text='a'}\nshow={color='red'}"))


def test_verbose_means_our_own_words_only():
    code = (
        "import logging, threading\nfrom ze_beacon import daemon\n"
        "class D(daemon.Daemon):\n    def wait(self): pass\n"
        "daemon.Daemon = D\ndaemon.run(verbose=True)\n"
        "print(logging.getLogger('websockets').isEnabledFor(logging.DEBUG), daemon.log.isEnabledFor(logging.DEBUG))\n"
    )
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=20)
    assert p.stdout.strip() == "False True", p.stderr
    assert logging.getLogger("beacon.adapters").parent is logging.getLogger("beacon")


def test_a_strange_answer_is_not_well(monkeypatch):
    import http.client
    import urllib.request

    def strange(*_a, **_k):
        raise http.client.BadStatusLine("SSH-2.0")

    monkeypatch.setattr(urllib.request, "urlopen", strange)
    assert watch.check({"url": "http://127.0.0.1"}) is False


def test_mqtt_survives_any_message():
    a = mqtt.Listener(Box(), {"host": "x"})
    a.prefix, a.known, a.sent = "ze-beacon", {}, {}
    for payload in (b"[" * 5000, b'{"brightness": 1e999}', b"\xff", b"3", b'{"color": {"r": "x"}}'):
        a._message(None, None, type("M", (), {"payload": payload, "topic": "ze-beacon/AB/set"}))


def test_no_state_for_ever(served):  # noqa: F811
    _, d = served
    assert not d.handle({"op": "state", "source": "x", "state": "error", "ttl": float("nan")})["ok"]
    assert not d.book.sources


def test_a_lua_script_that_hangs_ends(served, tmp_path):  # noqa: F811
    pytest.importorskip("lupa")
    _rack, d = served
    path = tmp_path / "stuck.lua"
    path.write_text("function frame(t, i, n) if t > 0.3 then table.move({}, 1, 1e12, 1, {}) end return 'red' end")
    begin = time.monotonic()
    p = subprocess.run([*BEACON, "play", str(path)], capture_output=True, timeout=20)
    assert p.returncode != 0 and time.monotonic() - begin < 12
    until(lambda: not d.live, why="given back")
    path.write_text("print('\\27]52;c;eA==\\7') function frame(t, i, n) return 'red' end")
    p = subprocess.run([*BEACON, "play", str(path), "--seconds", "0.2"], capture_output=True, timeout=20)
    assert p.returncode == 0 and b"\x1b" not in p.stdout


def test_dark_lamps_and_fingers(served):  # noqa: F811
    rack, d = served
    one = d.lamps[sim_serial(1)].beacon
    d.handle({"op": "show", "line": "scene candle", "on": "sim-1"})
    d.handle({"op": "show", "line": "off", "on": "sim-1"})
    d.handle({"op": "state", "source": "x", "state": "error", "ttl": 600})
    with Link() as link:
        stage = Stage(link, "test", "sim-1")
        until(lambda: stage.draw([RED]) and shows(rack, 1)["on"] == "1", why="on for the program")
        stage.leave()
        until(lambda: shows(rack, 1)["on"] == "0", why="off again, although a scene was chosen before")
    rack.unplug(sim_serial(1))
    until(lambda: sim_serial(1) not in d.lamps, why="gone")
    rack.plug(sim_serial(1))
    until(
        lambda: sim_serial(1) in d.lamps and shows(rack, 1)["on"] == "0", why="still off after it was plugged in anew"
    )
    one = d.lamps[sim_serial(1)].beacon
    d._touch(one, "tap")
    until(lambda: shows(rack, 1)["scene"].startswith("error") and shows(rack, 1)["on"] == "1", why="a tap lights it")
    assert not d.book.sources["x"].acknowledged


def test_the_end_of_the_daemon_leaves_no_show_behind(own_world):
    with Rack(2) as rack:
        d = Daemon(settings={}).start()
        until(lambda: len(d.lamps) == 2, why="lamps")
        d.handle({"op": "newyear", "rehearse": True})
        until(lambda: shows(rack, 1)["scene"].startswith("garland"), why="show")
        d.close()
        assert {shows(rack, i)["show"] for i in (1, 2)} == {"base"}


def test_a_late_start_of_the_party():
    day = dt.datetime(2027, 1, 1)
    late = newyear.Plan.make("00:00", now=(day + dt.timedelta(minutes=20)).timestamp())
    assert late.midnight == day.timestamp() and "champagne" in late.look(late.begin, 0, 15)
    evening = newyear.Plan.make("00:00", now=(day - dt.timedelta(hours=5)).timestamp())
    assert evening.midnight == day.timestamp()


def test_run_does_not_care_about_a_broken_configuration(own_world):
    (own_world / "config" / "config.toml").write_text("[[broken")
    p = subprocess.run([*BEACON, "run", "--", "true"], capture_output=True, text=True, timeout=20)
    assert (p.returncode, p.stderr) == (0, "")


def test_the_installer_sees_a_newer_file(tmp_path, monkeypatch):
    path = tmp_path / "settings.json"
    path.write_text("{}")

    def answer(_):
        path.write_text('{"permissions": {}}')
        return "y"

    monkeypatch.setattr("builtins.input", answer)
    monkeypatch.setattr(sys, "stdin", type("T", (), {"isatty": lambda self: True})())
    with pytest.raises(UsageError, match="changed in the meantime"):
        hook_install.change(path, True, yes=False, dry_run=False)
    assert path.read_text() == '{"permissions": {}}'


def test_a_series_keeps_its_wall_clock_time(monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Bratislava")
    time.tzset()
    try:
        text = (
            'BEGIN:VEVENT\nDTSTART;TZID="Central Europe Standard Time":20260105T100000\nRRULE:FREQ=WEEKLY\nEND:VEVENT\n'
        )
        begin = dt.datetime(2026, 7, 1).astimezone()
        got = calendar.meetings(text, begin, begin + dt.timedelta(days=7))
        assert [t.astimezone().strftime("%m-%d %H:%M") for t in got] == ["07-06 10:00"]
    finally:
        monkeypatch.undo()
        time.tzset()


def test_errors_while_opening_are_ours(own_world):
    with Rack(1), pytest.raises(BeaconError):
        port = next(iter(__import__("ze_beacon").find_ports()))
        with pytest.MonkeyPatch.context() as m:
            m.setattr("serial.Serial", lambda *a, **k: (_ for _ in ()).throw(threading.ThreadError("termios")))
            Beacon(port)


def test_a_vanishing_link_does_not_hide_the_others(own_world):
    from ze_beacon import find_ports

    with Rack(3) as rack:
        rack._links[sim_serial(2)].unlink()
        rack._links[sim_serial(2)].symlink_to("/dev/pts/no-such")
        assert [p.serial for p in find_ports()] == [sim_serial(1), sim_serial(3)]
