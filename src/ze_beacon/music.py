"""Lamps that follow what the computer plays: beacon music.

The sound is measured in blocks of 23 ms and forgotten: only some levels leave this module, nothing is stored. On Linux it comes from
the monitor of the default output (parec, there with PulseAudio and PipeWire). Anything else can pipe samples in:

    ffmpeg -i song.flac -f s16le -ac 1 -ar 22050 - | beacon music --stdin

The firmware lets no lamp flash more than three times in a second, so a wild song is safe too."""

from __future__ import annotations

import colorsys
import math
import os
import shutil
import subprocess
import sys
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import IO, Any

from .errors import Busy, UsageError
from .link import Color, Link, Stage

RATE = 22050
HOP = 512
BANDS = 16
SILENT_DB = -65.0
QUIET_DB = SILENT_DB + 16  # whatever is quieter than this does not get full light
RANGE_DB = 36.0  # from dark to full light
Frame = list[tuple[Color, Color]]


@dataclass
class Levels:
    """All from 0 to 1, fitted to the loudness of the last seconds."""

    bass: float = 0.0
    mid: float = 0.0
    high: float = 0.0
    beat: float = 0.0  # 1 at a beat, then falling
    loud: float = 0.0
    bands: list[float] = field(default_factory=lambda: [0.0] * BANDS)
    silent: float = 0.0  # seconds without sound


class Analyser:
    def __init__(self) -> None:
        try:
            import numpy as np
        except ImportError:
            raise UsageError("music needs numpy: pip install 'ze-beacon[music]'") from None
        self.np = np
        self.window = np.hanning(2 * HOP)
        self.tail = np.zeros(HOP)
        edges = np.geomspace(40, 10000, BANDS + 1) * 2 * HOP / RATE
        lo = np.floor(edges[:-1]).astype(int)
        hi = np.maximum(np.ceil(edges[1:]).astype(int), lo + 1)
        self.slices = list(zip(lo.tolist(), hi.tolist(), strict=True))
        self.top = [QUIET_DB] * 4
        self.past: deque[float] = deque(maxlen=round(1.0 * RATE / HOP))
        self.since_beat = 9.0
        self.levels = Levels()

    def feed(self, block: Any) -> Levels:
        """HOP samples, -1..1."""
        np, old = self.np, self.levels
        dt = HOP / RATE
        data = np.concatenate((self.tail, block))
        self.tail = np.asarray(block)
        power = np.abs(np.fft.rfft(data * self.window)) ** 2 / (HOP * HOP / 4)
        band = [float(power[a:b].sum()) for a, b in self.slices]
        groups = (sum(band[:4]), sum(band[4:10]), sum(band[10:]), sum(band))
        db = [10 * math.log10(g + 1e-12) for g in groups]
        level = []
        for i, x in enumerate(db):  # the loudest of the last seconds is full light
            self.top[i] = max(x, self.top[i] - 1.5 * dt, QUIET_DB)
            level.append(min(max((x - self.top[i]) / RANGE_DB + 1, 0), 1))
        loudest = self.top[3]
        bands = [min(max((10 * math.log10(b + 1e-12) - loudest + 8) / RANGE_DB + 1, 0), 1) for b in band]

        self.since_beat += dt
        usual = sum(self.past) / len(self.past) if self.past else db[0]
        beat = old.beat * math.exp(-dt / 0.18)
        rise = db[0] - (self.past[-1] if self.past else db[0])
        if db[0] > usual + 3 and rise > 1.5 and self.since_beat > 0.28 and db[0] > SILENT_DB + 10:
            beat, self.since_beat = 1.0, 0.0
        self.past.append(db[0])

        def smooth(new: float, was: float, fall: float) -> float:
            return new if new > was else was + (new - was) * (1 - math.exp(-dt / fall))

        self.levels = Levels(
            bass=smooth(level[0], old.bass, 0.15),
            mid=smooth(level[1], old.mid, 0.2),
            high=smooth(level[2], old.high, 0.12),
            beat=beat,
            loud=smooth(level[3], old.loud, 0.3),
            bands=[smooth(b, o, 0.15) for b, o in zip(bands, old.bands, strict=True)],
            silent=0.0 if db[3] > SILENT_DB else old.silent + dt,
        )
        return self.levels


class Ear:
    """Listens in a thread of its own; "levels" is always the newest."""

    def __init__(self, stream: IO[bytes] | None = None, device: str = "@DEFAULT_MONITOR@") -> None:
        self.analyser = Analyser()
        self._process: subprocess.Popen[bytes] | None = None
        if stream is None:
            if not shutil.which("parec"):
                raise UsageError("no parec here (package pulseaudio-utils). Or pipe samples in: beacon music --stdin")
            cmd = ["parec", f"--device={device}", "--format=s16le", f"--rate={RATE}", "--channels=1", "--raw"]
            cmd += ["--latency-msec=25", "--client-name=ze-beacon", "--stream-name=levels"]
            self._process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            stream = self._process.stdout
        self._stream: Any = stream
        self.levels = Levels()
        self.ended = False
        self._heard = time.monotonic()
        threading.Thread(target=self._loop, name="ear", daemon=True).start()

    def _loop(self) -> None:
        np = self.analyser.np
        fd = self._stream.fileno()
        while data := _read(fd, HOP * 2):
            block = np.frombuffer(data.ljust(HOP * 2, b"\0"), dtype="<i2") / 32768
            self.levels = self.analyser.feed(block)
            self._heard = time.monotonic()
        self.ended = True

    def now(self) -> Levels:
        """The levels, dark when the sound system sends nothing any more (a suspended output does that)."""
        gap = time.monotonic() - self._heard
        return Levels(silent=gap) if gap > 0.5 else self.levels

    def close(self) -> None:
        if self._process:
            self._process.terminate()


def _read(fd: int, size: int) -> bytes:
    """Past the buffer of Python: a thread that waits in there would not let the program end."""
    data = b""
    while len(data) < size and (more := os.read(fd, size - len(data))):
        data += more
    return data


# ---------------------------------------------------------------- pictures
def hsv(h: float, s: float, v: float) -> Color:
    """v is the brightness the eye sees; the light goes with its power of 2.2."""
    r, g, b = colorsys.hsv_to_rgb(h % 1.0, min(max(s, 0.0), 1.0), 1.0)
    light = min(max(v, 0.0), 1.0) ** 2.2
    return r * light, g * light, b * light


def pulse(x: Levels, t: float, n: int, _: list[Levels]) -> Frame:
    """Bass on the tip, treble on the side; the colour walks slowly."""
    out = []
    for i in range(n):
        hue = t / 40 + i / max(n, 6) * 0.5
        out.append(
            (hsv(hue, 0.95, 0.12 + 0.88 * x.bass * (0.6 + 0.4 * x.beat)), hsv(hue + 0.45, 0.8, 0.08 + 0.8 * x.high))
        )
    return out


def vu(x: Levels, t: float, n: int, _: list[Levels]) -> Frame:
    """All lamps are one level meter: green, amber, red. One lamp alone changes its colour instead."""
    hue = lambda at: 0.36 * (1 - at) ** 0.8  # noqa: E731
    if n == 1:
        c = hsv(hue(x.loud), 1, 0.15 + 0.85 * x.loud)
        return [(c, hsv(hue(x.loud), 1, 0.1 + 0.6 * x.beat))]
    out = []
    for i in range(n):
        at = i / (n - 1)
        v = min(max(x.loud * n - i, 0), 1)
        out.append((hsv(hue(at), 1, 0.06 + 0.94 * v), hsv(hue(at), 1, 0.04 + 0.6 * v)))
    return out


def spectrum(x: Levels, t: float, n: int, _: list[Levels]) -> Frame:
    """Low tones on the first lamp, high ones on the last."""
    out = []
    for i in range(n):
        a = i * BANDS // n
        b = max((i + 1) * BANDS // n, a + 1)
        v = max(x.bands[a:b])
        out.append((hsv(i / n * 0.8, 1, 0.05 + 0.95 * v), hsv(i / n * 0.8 + 0.08, 1, 0.04 + 0.7 * v * v)))
    return out


def wave(x: Levels, t: float, n: int, past: list[Levels]) -> Frame:
    """The bass runs from the first lamp to the last."""
    out = []
    for i in range(n):
        then = past[max(len(past) - 1 - 2 * i, 0)]
        hue = t / 30 + i * 0.02
        out.append((hsv(hue, 0.9, 0.06 + 0.94 * then.bass), hsv(hue + 0.1, 0.9, 0.05 + 0.6 * then.beat)))
    return out


MODES: dict[str, Callable[[Levels, float, int, list[Levels]], Frame]] = {
    "pulse": pulse,
    "vu": vu,
    "spectrum": spectrum,
    "wave": wave,
}


def run(mode: str, on: str | None, stdin: bool, seconds: float | None = None, quiet: bool = False) -> int:
    picture = MODES[mode]
    ear = Ear(sys.stdin.buffer if stdin else None)
    start = time.monotonic()
    with Link() as link:
        stage: Stage | None = None
        again = 0.0
        past: deque[Levels] = deque([Levels()], maxlen=200)
        try:
            if not quiet:
                print("Listening. The lamps join in when something plays. Ctrl-C ends.", flush=True)
            while (t := time.monotonic() - start) < (seconds or math.inf) and not ear.ended:
                x = ear.now()
                past.append(x)
                if stage is None and x.silent < 0.5 and time.monotonic() >= again:
                    try:
                        stage = Stage(link, "music", on)
                    except Busy:  # the New Year show; wait until it is over
                        again = time.monotonic() + 5
                elif stage and x.silent > 8:  # a pause gives the lamps back
                    stage.leave()
                    stage = None
                if stage and not stage.draw(picture(x, t, len(stage.lamps), list(past))):
                    if not quiet:
                        print("Somebody has chosen another look for the lamps.")
                    return 0
                time.sleep(0.03 if stage else 0.1)
        except KeyboardInterrupt:
            pass
        finally:
            ear.close()
            if stage:
                stage.leave()
    return 0
