"""Rules, quiet hours, switched-off lamps, desktop notifications on a private bus."""

from __future__ import annotations

import datetime as dt
import shutil
import subprocess
import sys

import pytest
from test_daemon import shows, until

from ze_beacon import config, paths
from ze_beacon.adapters import notifications
from ze_beacon.config import tomllib
from ze_beacon.daemon import Daemon
from ze_beacon.errors import UsageError
from ze_beacon.rules import EXAMPLE, Rules
from ze_beacon.sim import Rack, sim_serial

TELEGRAM = {"source": "notification", "app": "Telegram Desktop", "urgency": "normal"}


def rules(text):
    return Rules(tomllib.loads(text))


@pytest.fixture
def one(own_world):
    with Rack(2) as rack:
        d = Daemon(settings={}).start()
        until(lambda: len(d.lamps) == 2, why="lamps")
        try:
            yield rack, d
        finally:
            d.close()


# ---------------------------------------------------------------- the file
def test_the_example_file():
    r = Rules(tomllib.loads(EXAMPLE))
    assert r.find(TELEGRAM).number == 1
    assert r.find({"source": "notification", "app": "org.gnome.Evolution"}).number == 2
    assert r.find({"source": "notification", "app": "x", "urgency": "critical"}).always
    assert r.find({"source": "notification", "app": "x", "urgency": "low"}) is None
    assert r.quiet.level == 5 and r.uses("notification") and not r.uses("claude")


def test_the_first_rule_wins():
    r = rules("""
        [[rule]]
        when = { source = "claude", state = "working", project = "*/secret" }
        show = { nothing = true }
        [[rule]]
        when = { source = "claude", state = ["working", "busy"] }
        show = { state = "working", color = "violet", on = "desk", for = "1h" }
    """)
    assert r.find({"source": "claude", "state": "working", "project": "/a/secret"}).nothing
    two = r.find({"source": "Claude", "state": "busy", "project": "/a"})
    assert (two.look, two.on, two.lasts) == ("state working color=8020ff", "desk", 3600)
    assert r.find({"source": "claude", "state": "done"}) is None


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("[[rule]]\nwhen={}\nshow={state='done'}", "rule 1: an empty when"),
        ("[[rule]]\nwhen={app='a'}", "rule 1: a rule needs"),
        ("[[rule]]\nwhen={app='a'}\nshow={state='x'}", "rule 1: unknown state 'x'"),
        ("[[rule]]\nwhen={app='a'}\nshow={colour='red'}", "rule 1: unknown key 'colour'"),
        ("[[rule]]\nwhen={app='a'}\nshow={color='mauve'}", "rule 1: not a colour"),
        ("[[rule]]\nwhen={app='a'}\nshow={for='soon'}", "rule 1: not a time"),
        ("[[rule]]\nwhen={app='a'}\nshow={scene='a\\nsave'}", "rule 1: not a good name"),
        ("[[rule]]\nwhen={app='a'}\nshow={scene='a', state='done'}", "rule 1: show has a scene or a state"),
        ("rule = 3", "two brackets"),
        ("[quiet]\nfrom='22:00'", "needs from and to"),
        ("[quiet]\nfrom='25:00'\nto='07:00'", "not a time of day"),
        ("[quiet]\nfrom='22:00'\nto='07:00'\nlevel=200", "level is 0 to 100"),
    ],
)
def test_mistakes_are_explained(text, why):
    with pytest.raises(UsageError, match=why.replace("(", r"\(")):
        rules(text)


def test_quiet_hours_over_midnight():
    r = rules("[quiet]\nfrom='22:30'\nto='07:30'")
    at = lambda h, m: r.quiet_now(dt.datetime(2026, 12, 31, h, m))  # noqa: E731
    assert at(22, 30) and at(0, 0) and at(7, 29)
    assert not at(22, 29) and not at(7, 30) and not at(12, 0)
    noon = rules("[quiet]\nfrom='12:00'\nto='13:00'")
    assert noon.quiet_now(dt.datetime(2026, 1, 1, 12, 30)) and not noon.quiet_now(dt.datetime(2026, 1, 1, 0, 0))


# ---------------------------------------------------------------- in the daemon
def test_an_event_lights_its_lamp(one):
    rack, d = one
    d.rules = rules("[[rule]]\nwhen={app='Telegram'}\nshow={scene='pulse', color='#2aabee', on='sim-2', for='1m'}")
    assert d.event(TELEGRAM).number == 1
    until(lambda: shows(rack, 2)["scene"].startswith("pulse,color=2aabee"), why="pulse")
    assert shows(rack, 1)["scene"] == "idle"
    assert d.event({"source": "notification", "app": "other"}) is None


def test_quiet_and_do_not_disturb(one):
    rack, d = one
    text = "[[rule]]\nwhen={app='a'}\nshow={for='1m'}\n[[rule]]\nwhen={app='b'}\nshow={for='1m'}\nalways=true\n"
    d.rules = rules(text)
    d.handle({"op": "dnd", "seconds": 60})
    assert d.event({"app": "a"}) is None and d.event({"app": "b"})
    d.handle({"op": "dnd", "seconds": 0})
    assert d.event({"app": "a"})
    d.rules = rules(text + "[quiet]\nfrom='00:00'\nto='23:59'\nlevel=5")
    d.poke()
    until(lambda: shows(rack, 1)["bright"] == "5", why="dim")
    assert d.event({"app": "a"}) is None
    d.handle({"op": "newyear", "rehearse": True})  # somebody wants to see this one
    until(lambda: shows(rack, 1)["bright"] == "100", why="bright for the show")
    d.handle({"op": "stop"})
    until(lambda: shows(rack, 1)["bright"] == "5", why="dim again")
    d.handle({"op": "save"})
    d.rules = rules("")
    d.poke()
    until(lambda: shows(rack, 1)["bright"] == "100", why="bright again")


def test_off_stays_off(one):
    rack, d = one
    d.handle({"op": "show", "line": "off", "on": "sim-1"})
    d.handle({"op": "state", "source": "x", "state": "error"})
    until(lambda: shows(rack, 2)["scene"].startswith("error"), why="error on the other")
    assert shows(rack, 1)["on"] == "0"
    rack.unplug(sim_serial(2))
    until(lambda: len(d.lamps) == 1, why="unplugged")
    assert shows(rack, 1)["on"] == "0"
    d.handle({"op": "show", "line": "on", "on": "sim-1"})
    until(lambda: shows(rack, 1)["scene"].startswith("error"), why="error when on again")
    d.handle({"op": "show", "line": "off", "on": "sim-1"})
    d.handle({"op": "show", "line": "scene ocean", "on": "sim-1"})
    assert shows(rack, 1)["on"] == "1"


def test_a_state_follows_a_rule(one):
    rack, d = one
    d.rules = rules("[[rule]]\nwhen={source='claude', state='waiting'}\nshow={state='waiting', on='sim-2'}")
    d.handle({"op": "state", "source": "claude:1", "kind": "claude", "state": "waiting"})
    until(lambda: shows(rack, 2)["scene"].startswith("waiting"), why="waiting")
    assert shows(rack, 1)["scene"] == "idle"


def test_the_saved_file_is_read_again(one):
    _, d = one
    path = paths.config_file()
    path.write_text("[[rule]]\nwhen={app='a'}\nshow={state='notice'}")
    until(lambda: len(d.rules.rules) == 1, why="read")
    path.write_text("[[rule]\nbroken")
    until(lambda: d.config_error, why="told")
    assert len(d.rules.rules) == 1  # the old ones stay
    path.write_text("")
    until(lambda: not d.rules.rules and not d.config_error, why="read again")
    assert config.load() == {}


# ---------------------------------------------------------------- notifications
def test_only_name_and_urgency_leave_a_notification():
    body = (
        "Telegram Desktop",
        0,
        "",
        "Secret title",
        "Secret text",
        [],
        {"urgency": ("y", 2), "x": ("s", "Secret")},
        -1,
    )
    e = notifications.event_of("org.freedesktop.Notifications", "Notify", body)
    assert e == {"source": "notification", "app": "Telegram Desktop", "urgency": "critical"}
    body = ("org.gnome.Calendar", "id", {"title": ("s", "Secret"), "priority": ("s", "high")})
    e = notifications.event_of("org.gtk.Notifications", "AddNotification", body)
    assert e == {"source": "notification", "app": "org.gnome.Calendar", "urgency": "normal"}
    for bad in ((), ("a",), ("a", 0, "", "", "", [], None), ("a", 0, "", "", "", [], [])):
        assert notifications.event_of("org.freedesktop.Notifications", "Notify", bad) is None
    assert notifications.event_of("x", "Notify", body) is None


ON_A_PRIVATE_BUS = """
import sys, threading, time
from jeepney import DBusAddress, new_method_call
from jeepney.io.blocking import open_dbus_connection
from ze_beacon.adapters.notifications import Listener

got = []
class D:
    def event(self, e): got.append(e)
a = Listener(D(), {"follow_desktop": False})
a.start()
end = time.time() + 5
while a.status != "listening" and time.time() < end: time.sleep(0.01)
server = open_dbus_connection("SESSION")
from jeepney.bus_messages import message_bus
server.send_and_get_reply(message_bus.RequestName("org.freedesktop.Notifications"))
c = open_dbus_connection("SESSION")
to = DBusAddress("/org/freedesktop/Notifications", "org.freedesktop.Notifications", "org.freedesktop.Notifications")
for app in ("Telegram Desktop", "Mail"):
    c.send(new_method_call(to, "Notify", "susssasa{sv}i", (app, 0, "", "t", "b", [], {"urgency": ("y", 1)}, -1)))
while len(got) < 2 and time.time() < end: time.sleep(0.01)
print(a.status, [e["app"] for e in got])
"""


@pytest.mark.skipif(not shutil.which("dbus-run-session"), reason="needs dbus-run-session")
def test_notifications_on_a_private_bus():
    pytest.importorskip("jeepney")
    cmd = ["dbus-run-session", "--", sys.executable, "-c", ON_A_PRIVATE_BUS]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    assert p.stdout.strip() == "listening ['Telegram Desktop', 'Mail']", p.stderr
