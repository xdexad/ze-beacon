"""Commands that hold a state while they run: run, timer, progress. The lamp is never a reason for them to fail."""

from __future__ import annotations

import os
import re
import signal
import subprocess
import threading
import time
from typing import Any

from .errors import BeaconError, UsageError


class Holder:
    """Repeats a state until told otherwise, over the daemon or straight to the boards."""

    def __init__(self, source: str, on: str | None, args: Any) -> None:
        from .cli import Session

        self.source, self.on = source, on
        self._session = Session(args)
        self._lock = threading.Lock()
        self._request: dict[str, Any] | None = None
        self._wake = threading.Event()
        self._end = False
        try:
            self._session.__enter__()
        except BeaconError:
            self._end = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def _call(self, request: dict[str, Any]) -> None:
        with self._lock:
            try:
                self._session.call("state", source=self.source, on=self.on, **request)
            except BeaconError:
                pass  # no lamp, or it was pulled out

    def _loop(self) -> None:
        while not self._end:
            self._wake.wait(10)
            self._wake.clear()
            if self._request and not self._end:
                self._call(self._request)

    def hold(self, state: str, **more: Any) -> None:
        """Show it now and keep it alive."""
        self._request = {"state": state, "ttl": 30, **more}
        if not self._end:
            self._call(self._request)

    def finish(self, state: str | None, ttl: int = 300, **more: Any) -> None:
        self._end = True
        self._wake.set()
        self._thread.join(2)
        self._call({"state": state or "gone", "ttl": ttl, **more})
        self._session.__exit__()


def run(argv: list[str], on: str | None, args: Any) -> int:
    """working while the command runs, then done or error. The exit code is passed on."""
    if not argv:
        raise UsageError("what shall run? beacon run -- make test")
    try:
        child = subprocess.Popen(argv)
    except OSError as e:
        raise UsageError(f"cannot start {argv[0]}: {e.strerror}") from e
    old = signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl-C is for the command, it decides
    if os.name == "posix":
        signal.signal(signal.SIGTERM, lambda *_: child.terminate())
    holder = Holder(f"run:{os.path.basename(argv[0])}:{os.getpid()}", on, args)
    try:
        holder.hold("working", kind="run", project=os.getcwd())
        code = child.wait()
    finally:
        signal.signal(signal.SIGINT, old)
    if code < 0:
        code = 128 - code
    holder.finish("done" if code == 0 else "error", 300 if code == 0 else 3600)
    return code


def seconds(text: str) -> int:
    """'25m', '1h30m', '90', '45s' -> seconds."""
    m = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s?)?", text.strip())
    total = sum(int(x or 0) * f for x, f in zip(m.groups(), (3600, 60, 1), strict=True)) if m else 0
    if not 0 < total <= 86400:
        raise UsageError(f"not a time: {text!r}. Use 25m, 1h30m or 45s")
    return total


def timer(text: str, on: str | None, args: Any) -> int:
    total = seconds(text)
    end = time.monotonic() + total
    holder = Holder(f"timer:{os.getpid()}", on, args)
    last = None
    try:
        while (left := end - time.monotonic()) > 0:
            percent = round(100 * left / total)
            if percent != last:
                # full green drains to a warm red
                holder.hold("busy", look=f"scene progress n={percent} color=ff3008 color2=10d030")
                last = percent
            time.sleep(min(left, 0.5))
    except KeyboardInterrupt:
        holder.finish(None)
        return 130
    holder.finish("notice", 30, look="state notice color=ffb020")
    if not args.quiet:
        print(f"{text} are over")
    return 0
