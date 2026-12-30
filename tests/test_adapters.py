"""Adapters against small stand-in servers on this computer. No account of a real service is involved."""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import socket
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from test_daemon import until

from ze_beacon import adapters, secret
from ze_beacon.adapters import (
    calendar,
    discord,
    github,
    laptop,
    mail,
    matrix,
    mqtt,
    onair,
    slack,
    telegram,
    watch,
    webhook,
)
from ze_beacon.config import tomllib
from ze_beacon.daemon import Daemon
from ze_beacon.rules import Rules

TOKEN = "a-token-for-the-tests"


@pytest.fixture(autouse=True)
def tokens(monkeypatch):
    for name in secret.NAMES:
        monkeypatch.setenv(secret.variable(name), TOKEN)


class Box:
    """Stands for the daemon and keeps what it is told."""

    def __init__(self, rules=""):
        self.events, self.requests = [], []
        self.rules = Rules(tomllib.loads(rules))
        self.on_touch = []

    def event(self, event, usual=None):
        self.events.append(event)

    def handle(self, request):
        self.requests.append(request)
        return {"ok": True}

    def op_list(self, _):
        st = {"on": "1", "bright": "80", "scene": "candle", "show": "scene", "tip": "ff8800"}
        return {"boards": [{"serial": "AB12", "name": "tree-1", "status": st}]}


@pytest.fixture
def http():
    """A server that answers with a function (method, path, headers, body) -> (code, object)."""
    servers = []

    def make(answer):
        class Handler(BaseHTTPRequestHandler):
            def _do(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                code, reply = answer(self.command, self.path, self.headers, body)
                data = json.dumps(reply).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = _do

            def log_message(self, *_):
                pass

        s = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        s.daemon_threads = True
        threading.Thread(target=s.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        servers.append(s)
        return f"http://127.0.0.1:{s.server_address[1]}"

    yield make
    for s in servers:
        s.shutdown()
        s.server_close()


@pytest.fixture
def running():
    started = []

    def start(module, box, settings):
        a = module.Listener(box, settings)
        a.start()
        started.append(a)
        return a

    yield start
    for a in started:
        a.close()


# ---------------------------------------------------------------- tokens
def test_a_token_in_the_file_is_refused(running):
    a = running(telegram, Box(), {"token": "123:abc"})
    until(lambda: a.status.startswith("off:"), why="off")
    assert "config.toml" in a.status and "123" not in a.status


def test_no_token(running, monkeypatch):
    monkeypatch.delenv(secret.variable("slack"))
    monkeypatch.setattr(secret, "_keyring", lambda: None)
    pytest.importorskip("websockets")
    a = running(slack, Box(), {})
    until(lambda: "beacon secret set slack" in a.status, why="told")


def test_errors_never_show_the_token(running, http, caplog):
    server = http(lambda *_: (500, {}))
    a = running(telegram, Box(), {"server": server})
    until(lambda: a.status.startswith("trying"), why="trying again")
    refused = running(telegram, Box(), {"server": http(lambda *_: (401, {}))})
    until(lambda: refused.status.startswith("off:"), why="refused")
    nobody = running(telegram, Box(), {"server": "http://127.0.0.1:1"})
    until(lambda: nobody.status.startswith("trying"), why="not there")
    assert TOKEN not in caplog.text + a.status + refused.status + nobody.status


# ---------------------------------------------------------------- chats
def test_telegram(running, http):
    updates = [{"update_id": 5, "message": {"text": "old", "chat": {"type": "private"}, "from": {"username": "x"}}}]

    def answer(method, path, headers, body):
        assert path.startswith(f"/bot{TOKEN}/getUpdates?offset=")
        offset = int(path.split("offset=")[1].split("&")[0])
        if offset >= 0:
            assert offset >= 6
        return 200, {"ok": True, "result": [u for u in updates if u["update_id"] >= offset][-1 if offset < 0 else 0 :]}

    box = Box()
    a = running(telegram, box, {"server": http(answer), "wait": 0})
    until(lambda: a.status == "listening", why="listening")
    updates.append(
        {"update_id": 6, "message": {"text": "SECRET", "chat": {"type": "group"}, "from": {"username": "ann"}}}
    )
    until(lambda: box.events, why="event")
    assert box.events == [{"source": "telegram", "app": "Telegram", "sender": "ann", "chat": "group"}]


def test_matrix(running, http):
    def answer(method, path, headers, body):
        assert headers["Authorization"] == f"Bearer {TOKEN}"
        if "whoami" in path:
            return 200, {"user_id": "@lamp:x"}
        if "since=" not in path:
            return 200, {"next_batch": "1"}
        messages = [
            {"type": "m.room.encrypted", "sender": "@ann:x", "content": {"ciphertext": "SECRET"}},
            {"type": "m.room.message", "sender": "@lamp:x", "content": {"body": "my own"}},
        ]
        room = {"timeline": {"events": messages}}
        return 200, {"next_batch": "2", "rooms": {"join": {"!r:x": room}} if "since=1" in path else {}}

    box = Box()
    running(matrix, box, {"server": http(answer)})
    until(lambda: box.events, why="event")
    assert box.events == [{"source": "matrix", "app": "Matrix", "sender": "@ann:x"}]


@pytest.fixture
def ws():
    serve = pytest.importorskip("websockets.sync.server").serve
    servers = []

    def make(talk):
        def quiet(c):
            with contextlib.suppress(Exception):  # the client leaves in the middle of the talk
                talk(c)

        s = serve(quiet, "127.0.0.1", 0)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        servers.append(s)
        return f"ws://127.0.0.1:{s.socket.getsockname()[1]}"

    yield make
    for s in servers:
        s.shutdown()


def test_slack(running, http, ws):
    acknowledged = []

    def talk(c):
        event = {"type": "message", "text": "SECRET", "user": "U1", "channel_type": "im"}
        c.send(json.dumps({"type": "hello"}))
        c.send(json.dumps({"type": "events_api", "envelope_id": "e1", "payload": {"event": event}}))
        acknowledged.append(json.loads(c.recv(timeout=5)))
        c.recv(timeout=5)

    url = ws(talk)
    box = Box()
    running(slack, box, {"server": http(lambda *_: (200, {"ok": True, "url": url}))})
    until(lambda: box.events and acknowledged, why="event")
    assert box.events[0] == {"source": "slack", "app": "Slack", "sender": "U1", "chat": "im"}
    assert acknowledged == [{"envelope_id": "e1"}]


def test_discord(running, ws):
    hello = []

    def talk(c):
        c.send(json.dumps({"op": 10, "d": {"heartbeat_interval": 200}}))
        for _ in range(2):  # who it is, and the first heartbeat, in any order
            hello.append(json.loads(c.recv(timeout=5)))
        c.send(json.dumps({"op": 11}))
        c.send(json.dumps({"op": 0, "s": 1, "t": "READY", "d": {"user": {"id": "9"}}}))
        message = {
            "author": {"id": "1", "username": "ann"},
            "guild_id": "2",
            "content": "SECRET",
            "mentions": [{"id": "9"}],
        }
        c.send(json.dumps({"op": 0, "s": 2, "t": "MESSAGE_CREATE", "d": message}))
        c.recv(timeout=5)

    box = Box()
    running(discord, box, {"server": ws(talk)})
    until(lambda: box.events, why="event")
    assert box.events == [{"source": "discord", "app": "Discord", "sender": "ann", "chat": "mention"}]
    assert {m["op"] for m in hello} == {1, 2}
    assert next(m for m in hello if m["op"] == 2)["d"]["intents"] & (1 << 15) == 0  # does not ask for texts


# ---------------------------------------------------------------- mail
class FakeImap:
    def __init__(self):
        self.server = socket.create_server(("127.0.0.1", 0))
        self.port = self.server.getsockname()[1]
        self.lines, self.asked = [], []
        self.new = threading.Event()
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        c, _ = self.server.accept()
        f = c.makefile("rwb")

        def say(*lines):
            for x in lines:
                f.write(x.encode() + b"\r\n")
            f.flush()

        say("* OK ready")
        idle = 0
        while line := f.readline().decode().strip():
            tag, _, rest = line.partition(" ")
            word = rest.split(" ")[0].upper()
            self.asked.append(rest if word != "LOGIN" else "LOGIN")
            if word == "CAPABILITY":
                say("* CAPABILITY IMAP4rev1 IDLE", f"{tag} OK done")
            elif word in ("EXAMINE", "SELECT"):
                say("* 3 EXISTS", f"{tag} OK [READ-ONLY]")
            elif word == "IDLE":
                say("+ idling")
                idle += 1
                if idle == 1:
                    say("* 1 EXPUNGE")
                elif idle == 2:
                    say("* 3 EXISTS")
                f.readline()  # DONE
                say(f"{tag} OK done")
            elif word == "FETCH":
                head = "From: Ann <ann@example.org>\r\n\r\n"
                f.write(f"* 3 FETCH (BODY[HEADER.FIELDS (FROM)] {{{len(head)}}}\r\n{head})\r\n".encode())
                say(f"{tag} OK done")
            else:
                say(f"{tag} OK done")
                if word == "LOGOUT":
                    c.close()
                    return


def test_mail(running):
    server = FakeImap()
    box = Box("[[rule]]\nwhen={source='mail', sender='ann@example.org'}\nshow={color='red'}")
    running(mail, box, {"host": "127.0.0.1", "plain": True, "port": server.port, "user": "me"})
    until(lambda: box.events, why="event")
    assert box.events == [{"source": "mail", "app": "Mail", "sender": "ann@example.org"}]
    assert any(x.startswith("EXAMINE") for x in server.asked)
    assert not any("TEXT" in x or "SUBJECT" in x.upper() or x.upper().startswith("STORE") for x in server.asked)


# ---------------------------------------------------------------- webhook
def post(url, body, token=TOKEN, path="/event"):
    data = body if isinstance(body, bytes) else json.dumps(body).encode()
    r = urllib.request.Request(url + path, data, {"Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(r, timeout=5) as reply:
            return reply.status, json.loads(reply.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_webhook(running):
    d = Daemon(settings={})
    d.rules = Rules(tomllib.loads("[[rule]]\nwhen={source='door'}\nshow={color='red'}"))
    a = running(webhook, d, {"port": 0})
    until(lambda: a.status.startswith("listening on 127.0.0.1"), why="listening")
    url = f"http://127.0.0.1:{a.port}"
    assert post(url, {"source": "grafana", "state": "error", "ttl": 60})[0] == 200
    assert d.book.sources["web:grafana"].state == "error"
    assert post(url, {"source": "door"}) == (200, {"ok": True, "rule": 1})
    assert post(url, {"source": "window"}) == (200, {"ok": True, "rule": None})
    assert post(url, {"state": "error"}, token="wrong")[0] == 401
    assert post(url, {"state": "no such"})[0] == 400
    assert post(url, {"state": "done", "ttl": "x"})[0] == 400
    assert post(url, {"scene": "a\ndfu"})[0] == 400
    assert post(url, b"{")[0] == 400 and post(url, b"[1]")[0] == 400
    assert post(url, b" " * 5000)[0] == 413
    assert post(url, {}, path="/")[0] == 404
    d.close()


# ---------------------------------------------------------------- MQTT
class FakeBroker:
    """Enough of MQTT 3.1.1 for one client."""

    def __init__(self):
        self.server = socket.create_server(("127.0.0.1", 0))
        self.port = self.server.getsockname()[1]
        self.got, self.topics, self.c = {}, [], None
        threading.Thread(target=self._serve, daemon=True).start()

    def _read(self, n):
        data = b""
        while len(data) < n:
            more = self.c.recv(n - len(data))
            if not more:
                raise EOFError
            data += more
        return data

    def _packet(self):
        head = self._read(1)[0]
        size = shift = 0
        while True:
            b = self._read(1)[0]
            size |= (b & 127) << shift
            shift += 7
            if b < 128:
                return head, self._read(size)

    def _serve(self):
        self.c, _ = self.server.accept()
        try:
            while True:
                head, body = self._packet()
                kind = head >> 4
                if kind == 1:
                    self.c.sendall(b"\x20\x02\x00\x00")
                elif kind == 8:
                    self.topics.append(body)
                    self.c.sendall(b"\x90\x04" + body[:2] + b"\x01\x01")
                elif kind == 3:
                    n = int.from_bytes(body[:2], "big")
                    self.got[body[2 : 2 + n].decode()] = body[2 + n :]
                elif kind == 12:
                    self.c.sendall(b"\xd0\x00")
        except (EOFError, OSError):
            pass

    def publish(self, topic, body):
        data = len(topic).to_bytes(2, "big") + topic.encode() + json.dumps(body).encode()
        assert len(data) < 128
        self.c.sendall(bytes([0x30, len(data)]) + data)


def test_mqtt(running):
    pytest.importorskip("paho.mqtt.client")
    broker, box = FakeBroker(), Box()
    a = running(mqtt, box, {"host": "127.0.0.1", "port": broker.port})
    until(lambda: "ze-beacon/AB12/state" in broker.got, why="state")
    about = json.loads(broker.got["homeassistant/light/ze_beacon_AB12/config"])
    assert about["command_topic"] == "ze-beacon/AB12/set" and about["device"]["name"] == "tree-1"
    assert json.loads(broker.got["ze-beacon/AB12/state"])["effect"] == "candle"
    broker.publish("ze-beacon/AB12/set", {"state": "ON", "color": {"r": 255, "g": 0, "b": 16}})
    broker.publish("ze-beacon/event", {"source": "bell", "state": "notice"})
    broker.publish("ze-beacon/AB12/set", {"effect": "a; dfu"})
    until(lambda: len(box.requests) >= 3, why="commands")
    assert box.requests[0] == {"op": "show", "on": "AB12", "line": "rgb all ff0010 300"}
    assert box.requests[2]["state"] == "notice"
    for hook in box.on_touch:
        assert hook(type("B", (), {"serial": "AB12"}), "tap") is False
    until(lambda: broker.got.get("ze-beacon/AB12/touch") == b"tap", why="touch")
    a.close()
    until(lambda: broker.got.get("ze-beacon/online") == b"0", why="says goodbye")


# ---------------------------------------------------------------- this computer
def test_watch(running, http):
    code = [500]
    box = Box()
    w = {"name": "shop", "url": http(lambda *_: (code[0], {})), "every": "1s", "fails": 2}
    running(watch, box, [w])
    until(lambda: box.requests and box.requests[-1]["state"] == "error", why="error")
    code[0] = 200
    until(lambda: box.requests[-1]["state"] == "done", why="well again")
    assert watch.check({"command": "exit 0"}) and not watch.check({"command": "exit 1"})
    assert not watch.check({"command": "sleep 5", "timeout": 0.1}) and not watch.check({"tcp": "127.0.0.1:1"})
    a = running(watch, box, [{"name": "x"}])
    until(lambda: a.status.startswith("off: watch 1"), why="explained")


def run_of(workflow, conclusion, status="completed"):
    return {"workflow_id": workflow, "status": status, "conclusion": conclusion}


def test_github_verdict():
    good, bad, busy = run_of(1, "success"), run_of(1, "failure"), run_of(1, None, "in_progress")
    assert github.verdict([]) == "good" and github.verdict([good, bad]) == "good"
    assert github.verdict([bad, good]) == "error"
    assert github.verdict([busy, bad]) == "error"  # stays red until it is repaired
    assert github.verdict([busy, good]) == "working"
    assert github.verdict([good, run_of(2, "failure")]) == "error"
    assert (
        github.verdict([run_of(1, "cancelled"), bad]) == "error"
        and github.verdict([run_of(1, "cancelled"), good]) == "good"
    )


def test_laptop(running, monkeypatch):
    now = {"battery": 0.5, "charging": True}
    monkeypatch.setattr(laptop.Senses, "battery", lambda self: now["battery"])
    monkeypatch.setattr(laptop.Senses, "charging", lambda self: now["charging"])
    monkeypatch.setattr(laptop.Senses, "temperature", lambda self: 50.0)
    box = Box()
    a = laptop.Listener(box, {"low": 15})
    monkeypatch.setattr(a.stop, "wait", lambda t: threading.Event().wait(0.02) or a.stop.is_set())
    a.start()
    until(lambda: a.status == "watching", why="watching")
    now.update(battery=0.10, charging=False)
    until(lambda: len(box.events) >= 2, why="events")
    threading.Event().wait(0.2)
    a.close()
    assert sorted(e["name"] for e in box.events) == ["battery low", "power out"]  # told once


def test_on_air(tmp_path, monkeypatch):
    fd = tmp_path / "123" / "fd"
    fd.mkdir(parents=True)
    assert not onair.camera_in_use(tmp_path)
    (fd / "7").symlink_to("/dev/video0")
    assert onair.camera_in_use(tmp_path)
    lists = {"source-outputs": [["5", "1", "9"]], "sources": [["1", "out.monitor"], ["2", "mic"]]}
    monkeypatch.setattr(onair, "_short", lambda what: lists[what])
    assert not onair.microphone_in_use()  # listens to what the computer plays
    lists["source-outputs"].append(["6", "2", "9"])
    assert onair.microphone_in_use()


ICS = """BEGIN:VCALENDAR
BEGIN:VEVENT
DTSTART;TZID=Europe/Bratislava:20260105T090000
RRULE:FREQ=WEEKLY;BYDAY=MO,WE;UNTIL=20260131T000000Z
EXDATE;TZID=Europe/Bratislava:20260107T090000
SUMMARY:SECRET
END:VEVENT
BEGIN:VEVENT
DTSTART:20260106T120000Z
STATUS:CANCELLED
END:VEVENT
BEGIN:VEVENT
DTSTART:20260108T120000Z
END:VEVENT
BEGIN:VEVENT
DTSTART;VALUE=DATE:20260109
END:VEVENT
BEGIN:VEVENT
DTSTART:20260110T060000Z
RRULE:FREQ=DAILY;INTERVAL=2;COUNT=2
END:VEVENT
END:VCALENDAR
"""


def test_calendar():
    utc = dt.timezone.utc
    got = calendar.meetings(
        ICS.replace("\n", "\r\n"), dt.datetime(2026, 1, 1, tzinfo=utc), dt.datetime(2026, 1, 15, tzinfo=utc)
    )
    assert [t.astimezone(utc).strftime("%d %H:%M") for t in got] == [
        "05 08:00",
        "08 12:00",
        "10 06:00",
        "12 06:00",
        "12 08:00",
        "14 08:00",
    ]
    assert (
        calendar.meetings(
            "rubbish\nEND:VEVENT\n", dt.datetime(2026, 1, 1, tzinfo=utc), dt.datetime(2027, 1, 1, tzinfo=utc)
        )
        == []
    )


def test_the_daemon_starts_and_stops_what_the_file_says(own_world):
    d = Daemon(settings={})
    d.settings = {
        "watch": [{"name": "a", "command": "true"}],
        "program": [{"run": "flash --all"}],
        "webhook": {"enabled": False},
    }
    adapters.sync(d)
    assert set(d.adapters) == {"watch", "program"}
    until(lambda: d.adapters["program"].status.startswith("off: program 1"), why="only what draws")
    first = d.adapters["watch"]
    adapters.sync(d)
    assert d.adapters["watch"] is first
    d.settings = {}
    adapters.sync(d)
    assert not d.adapters and first.stop.is_set()
    d.close()
