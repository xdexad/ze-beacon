"""Desktop notifications of Linux: watch the session bus for programs that ask the desktop to show one.

Taken from each: the name of the program and the urgency. The title and the text arrive in the same message; they are not
looked at. Needs jeepney: pip install 'ze-beacon[notify]'.

Windows and macOS have no equal: Windows gives them only to packaged apps that the user has allowed (UserNotificationListener),
macOS to nobody."""

from __future__ import annotations

import subprocess
import sys
import time
from typing import Any

from . import Adapter, Broken

URGENCY = {0: "low", 1: "normal", 2: "critical"}
GTK_URGENCY = {"low": "low", "normal": "normal", "high": "normal", "urgent": "critical"}


def event_of(interface: str, member: str, body: tuple[Any, ...]) -> dict[str, str] | None:
    """Only the name and the urgency are read."""
    try:
        if (interface, member) == ("org.freedesktop.Notifications", "Notify"):
            hints = body[6]
            app = str(body[0] or hints.get("desktop-entry", ("s", ""))[1] or "unknown")
            urgency = URGENCY.get(hints.get("urgency", ("y", 1))[1], "normal")
        elif (interface, member) == ("org.gtk.Notifications", "AddNotification"):
            app = str(body[0])
            urgency = GTK_URGENCY.get(body[2].get("priority", ("s", "normal"))[1], "normal")
        else:
            return None
    except (IndexError, AttributeError, TypeError):
        return None
    return {"source": "notification", "app": app[:80], "urgency": urgency}


def desktop_is_quiet() -> bool:
    """ "Do not disturb" of GNOME."""
    try:
        cmd = ["gsettings", "get", "org.gnome.desktop.notifications", "show-banners"]
        return subprocess.run(cmd, capture_output=True, timeout=2).stdout.strip() == b"false"
    except (OSError, subprocess.TimeoutExpired):
        return False


class Listener(Adapter):
    name = "notifications"

    def run(self) -> None:
        if sys.platform != "linux":
            raise Broken("desktop notifications work on Linux only")
        try:
            from jeepney import DBusAddress, HeaderFields, MatchRule, MessageType, new_method_call
            from jeepney.io.blocking import open_dbus_connection
        except ImportError:
            raise Broken("needs jeepney: pip install 'ze-beacon[notify]'") from None
        rules = [
            MatchRule(type="method_call", interface="org.freedesktop.Notifications", member="Notify").serialise(),
            MatchRule(type="method_call", interface="org.gtk.Notifications", member="AddNotification").serialise(),
        ]
        bus = DBusAddress("/org/freedesktop/DBus", "org.freedesktop.DBus", "org.freedesktop.DBus.Monitoring")
        with open_dbus_connection("SESSION") as connection:
            connection.send_and_get_reply(new_method_call(bus, "BecomeMonitor", "asu", (rules, 0)))
            self.status = "listening"
            last: tuple[object, float] = (None, 0.0)
            while not self.stop.is_set():
                try:
                    message = connection.receive(timeout=5)
                except TimeoutError:
                    continue
                if message.header.message_type is not MessageType.method_call:
                    continue
                fields = message.header.fields
                event = event_of(
                    fields.get(HeaderFields.interface, ""), fields.get(HeaderFields.member, ""), message.body
                )
                now = time.monotonic()
                if (event, now - last[1] < 0.3) == (last[0], True):
                    continue  # GNOME hands a notification on over the same bus: it comes by twice
                last = (event, now)
                if event and not (self.settings.get("follow_desktop", True) and desktop_is_quiet()):
                    self.daemon.event(event)
