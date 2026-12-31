"""MQTT for smart homes. Each lamp appears in Home Assistant as a light with colour, brightness and effects.

    [mqtt]
    host = "192.168.1.5"
    user = "beacon"               # password: beacon secret set mqtt
    tls = false
    prefix = "ze-beacon"

Topics: ze-beacon/<serial>/set and /state (JSON), ze-beacon/<serial>/touch, ze-beacon/event (the same words as the webhook)."""

from __future__ import annotations

import json
from typing import Any

from .. import secret as store
from ..errors import BeaconError
from . import Adapter, Broken, Trouble
from .webhook import act

EFFECTS = ["garland", "classic", "tree", "snow", "candle", "champagne", "fireworks", "aurora"]
EFFECTS += ["ocean", "sunrise", "rain", "embers", "heartbeat", "rainbow", "breathe"]


def discovery(prefix: str, serial: str, name: str) -> dict[str, Any]:
    base = f"{prefix}/{serial}"
    return {
        "name": None,
        "unique_id": f"ze_beacon_{serial}",
        "schema": "json",
        "command_topic": f"{base}/set",
        "state_topic": f"{base}/state",
        "availability": [{"topic": f"{prefix}/online"}, {"topic": f"{base}/online"}],
        "availability_mode": "all",
        "payload_available": "1",
        "payload_not_available": "0",
        "brightness": True,
        "brightness_scale": 100,
        "supported_color_modes": ["rgb"],
        "effect": True,
        "effect_list": EFFECTS,
        "device": {"identifiers": [f"ze_beacon_{serial}"], "name": name, "model": "ZE Beacon"},
    }


def lines(command: dict[str, Any]) -> list[str]:
    """What Home Assistant wants, as protocol lines."""
    out = []
    if str(command.get("state", "ON")).upper() == "OFF":
        return ["off"]
    if "brightness" in command:
        out.append(f"bright {min(max(int(command['brightness']), 0), 100)}")
    if effect := command.get("effect"):
        if effect not in EFFECTS:
            raise ValueError("unknown effect")
        out.append(f"scene {effect}")
    elif isinstance(c := command.get("color"), dict):
        out.append("rgb all " + "".join(f"{min(max(int(c[k]), 0), 255):02x}" for k in "rgb") + " 300")
    return [*out, "on"]


def _password() -> str | None:
    try:
        return store.get("mqtt")
    except store.Locked:
        raise Trouble("the keyring is locked") from None


class Listener(Adapter):
    name = "mqtt"

    def run(self) -> None:
        try:
            import paho.mqtt.client as mqtt
        except ImportError:
            raise Broken("needs paho-mqtt: pip install 'ze-beacon[mqtt]'") from None
        s = self.settings
        if not s.get("host"):
            raise Broken("needs host")
        if "password" in s or "token" in s:
            raise Broken("no password belongs into config.toml. Take it out and run: beacon secret set mqtt")
        self.prefix = str(s.get("prefix", "ze-beacon"))
        self.known: dict[str, str] = {}
        self.sent: dict[str, str] = {}
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        if s.get("user"):
            client.username_pw_set(str(s["user"]), _password())
        if s.get("tls"):
            client.tls_set()
        client.will_set(f"{self.prefix}/online", "0", retain=True)
        client.on_connect = self._connected
        client.on_message = self._message
        client.connect(str(s["host"]), int(s.get("port", 8883 if s.get("tls") else 1883)), keepalive=60)
        client.loop_start()
        self.daemon.on_touch.append(touched := lambda b, gesture: self._touched(client, b.serial, gesture))
        try:
            while not self.stop.wait(1):
                self._tell(client)
        finally:
            self.daemon.on_touch.remove(touched)
            client.publish(f"{self.prefix}/online", "0", retain=True).wait_for_publish(2)
            client.disconnect()
            client.loop_stop()

    def _connected(self, client: Any, _data: Any, _flags: Any, reason: Any, _more: Any = None) -> None:
        if getattr(reason, "is_failure", False):
            self.status = "the broker refuses the login"
            return
        self.status = "connected"
        self.known.clear()
        self.sent.clear()
        client.subscribe([(f"{self.prefix}/+/set", 1), (f"{self.prefix}/event", 1)])
        client.publish(f"{self.prefix}/online", "1", retain=True)

    def _touched(self, client: Any, serial: str, gesture: str) -> bool:
        client.publish(f"{self.prefix}/{serial}/touch", gesture)
        return False  # the lamp does its usual thing as well

    def _message(self, client: Any, _data: Any, message: Any) -> None:
        try:
            body = json.loads(message.payload[:4096])
            if message.topic == f"{self.prefix}/event":
                act(self.daemon, body)
                return
            serial = message.topic.split("/")[-2]
            for line in lines(body):
                op = "send" if line.startswith("bright") else "show"
                self.daemon.handle({"op": op, "on": serial, "line": line})
            self._tell(client)
        except Exception:
            pass  # not for us; an error here would end the thread that listens

    def _tell(self, client: Any) -> None:
        if self.status != "connected":
            return
        rows = self.daemon.op_list({})["boards"]
        here = {r["serial"]: r["name"] for r in rows}
        for serial in [s for s in self.known if s not in here]:
            client.publish(f"{self.prefix}/{serial}/online", "0", retain=True)
            del self.known[serial]
        for r in rows:
            serial, st = r["serial"], r.get("status")
            if self.known.get(serial) != r["name"]:
                self.known[serial] = r["name"]
                topic = f"homeassistant/light/ze_beacon_{serial}/config"
                client.publish(topic, json.dumps(discovery(self.prefix, serial, r["name"])), retain=True)
                client.publish(f"{self.prefix}/{serial}/online", "1", retain=True)
                self.sent.pop(serial, None)
            if not st:
                continue
            scene = st["scene"].partition(",")[0]
            state: dict[str, Any] = {"state": "OFF" if st["on"] == "0" else "ON", "brightness": int(st["bright"])}
            state["color_mode"] = "rgb"
            state["effect"] = scene if scene in EFFECTS and st["show"] != "rgb" else None
            if st["show"] == "rgb":
                state["color"] = dict(zip("rgb", (int(st["tip"][i : i + 2], 16) for i in (0, 2, 4)), strict=True))
            text = json.dumps(state)
            if self.sent.get(serial) != text:
                self.sent[serial] = text
                client.publish(f"{self.prefix}/{serial}/state", text, retain=True)


__all__ = ["BeaconError", "Listener", "discovery", "lines"]
