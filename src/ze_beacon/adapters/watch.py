"""Servers and anything else that can be asked: red until it is well again.

[[watch]]
name = "shop"
url = "https://example.org/health"     # any answer below 400 is good

[[watch]]
name = "printer"
tcp = "192.168.1.20:9100"
every = "30s"

[[watch]]
name = "backup"
command = "test $(find /backup -mtime -1 | wc -l) -gt 0"     # exit code 0 is good
every = "1h"
on = "desk"                            # also: fails = 2, how many in a row until it is told"""

from __future__ import annotations

import socket
import subprocess
import threading
import urllib.error
import urllib.request
from typing import Any

from ..rules import seconds
from . import Adapter, Broken


def check(w: dict[str, Any]) -> bool:
    limit = float(w.get("timeout", 10))
    try:
        if url := w.get("url"):
            request = urllib.request.Request(url, headers={"User-Agent": "ze-beacon"})
            with urllib.request.urlopen(request, timeout=limit) as r:
                return r.status < 400
        if address := w.get("tcp"):
            host, _, port = address.rpartition(":")
            with socket.create_connection((host, int(port)), limit):
                return True
        run = subprocess.run(w["command"], shell=True, capture_output=True, timeout=limit, stdin=subprocess.DEVNULL)
        return run.returncode == 0
    except Exception:  # whatever it answered, it was not well
        return False


class Listener(Adapter):
    name = "watch"

    def run(self) -> None:
        for i, w in enumerate(self.settings, 1):
            if not isinstance(w, dict) or not w.get("name") or sum(k in w for k in ("url", "tcp", "command")) != 1:
                raise Broken(f"watch {i} needs a name and one of url, tcp or command")
            if w.get("url") and not str(w["url"]).startswith(("http://", "https://")):
                raise Broken(f"watch {i}: the url begins with http:// or https://")
            w["_every"] = seconds(w.get("every", "1m"))
        self.bad: set[str] = set()
        self.status = f"watching {len(self.settings)}"
        for w in self.settings:
            threading.Thread(target=self._one, args=(w,), name=f"watch {w['name']}", daemon=True).start()
        self.stop.wait()

    def _one(self, w: dict[str, Any]) -> None:
        failures, down = 0, False
        name, every = str(w["name"]), w["_every"]
        while not self.stop.is_set():
            good = check(w)
            failures = 0 if good else failures + 1
            request = {"op": "state", "source": f"watch:{name}", "kind": "watch", "name": name, "on": w.get("on")}
            if failures >= int(w.get("fails", 2)):
                down = True
                self.daemon.handle({**request, "state": "error", "ttl": every * 3 + 30})
            elif good and down:
                down = False
                self.daemon.handle({**request, "state": "done", "ttl": 60})
            (self.bad.add if down else self.bad.discard)(name)
            self.status = (
                f"not well: {', '.join(sorted(self.bad))}" if self.bad else f"watching {len(self.settings)}, all well"
            )
            self.stop.wait(every if good or down else min(every, 10))  # look again soon when in doubt
