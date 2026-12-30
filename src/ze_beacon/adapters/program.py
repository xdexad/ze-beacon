"""Programs that the daemon keeps running: music, a script, whatever draws.

[[program]]
run = "music --mode vu --on desk"

[[program]]
run = "play /home/me/desk.lua --on shelf"
"""

from __future__ import annotations

import shlex
import subprocess
import sys
import threading

from . import Adapter, Broken

ALLOWED = ("music", "play", "timer")


class Listener(Adapter):
    name = "program"

    def run(self) -> None:
        lines = []
        for i, p in enumerate(self.settings, 1):
            words = shlex.split(str(p.get("run", ""))) if isinstance(p, dict) else []
            if not words or words[0] not in ALLOWED:
                raise Broken(f"program {i}: run begins with one of {', '.join(ALLOWED)}")
            lines.append(words)
        self.status = f"{len(lines)} programs"
        threads = [threading.Thread(target=self._keep, args=(w,), daemon=True) for w in lines]
        for t in threads:
            t.start()
        self.stop.wait()

    def _keep(self, words: list[str]) -> None:
        pause = 5.0
        while not self.stop.is_set():
            child = subprocess.Popen(
                [sys.executable, "-m", "ze_beacon", *words, "--quiet"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
            )
            while child.poll() is None and not self.stop.wait(0.5):
                pass
            if child.poll() is None:
                child.terminate()
                return
            if child.returncode == 0:
                return  # its time is over, or somebody has chosen another look
            self.stop.wait(pause)
            pause = min(pause * 2, 300)
