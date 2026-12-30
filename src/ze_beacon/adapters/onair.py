"""On air: steady red while a program uses the camera or the microphone. Linux.

[onair]
on = "door"
camera = true
microphone = true"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from . import Adapter, Broken


def camera_in_use(proc: Path = Path("/proc")) -> bool:
    """Whether a program of this user holds a camera open."""
    for fd in proc.glob("[0-9]*/fd"):
        try:
            with os.scandir(fd) as entries:
                for e in entries:
                    if os.readlink(e.path).startswith("/dev/video"):
                        return True
        except OSError:
            continue  # it has ended, or belongs to somebody else
    return False


def _short(what: str) -> list[list[str]]:
    p = subprocess.run(["pactl", "list", "short", what], capture_output=True, text=True, timeout=5)
    return [line.split("\t") for line in p.stdout.splitlines()]


def microphone_in_use() -> bool:
    """Whether something records from a real input. The monitor of an output, as "beacon music" uses it, does not count."""
    recordings = _short("source-outputs")
    if not recordings:
        return False
    monitors = {row[0] for row in _short("sources") if len(row) > 1 and row[1].endswith(".monitor")}
    return any(len(row) > 1 and row[1] not in monitors for row in recordings)


class Listener(Adapter):
    name = "onair"

    def run(self) -> None:
        if sys.platform != "linux":
            raise Broken("works on Linux only")
        camera = self.settings.get("camera", True)
        microphone = self.settings.get("microphone", True) and shutil.which("pactl")
        self.status = "watching"
        lit = False
        while not self.stop.is_set():
            busy = (camera and camera_in_use()) or (microphone and microphone_in_use())
            if busy or lit:
                request = {"op": "state", "source": "onair", "kind": "onair", "on": self.settings.get("on")}
                self.daemon.handle({**request, "state": "busy" if busy else "gone", "ttl": 15})
            lit = bool(busy)
            self.status = "on air" if busy else "watching"
            self.stop.wait(3)
