"""What a script can ask about the computer. A sense that this system does not have answers None."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

POWER = Path("/sys/class/power_supply")
THERMAL = Path("/sys/class/thermal")


def _read(path: Path) -> str | None:
    try:
        return path.read_text().strip()
    except OSError:
        return None


class Senses:
    """Each value is measured at most a few times a second, however often it is asked for."""

    def __init__(self) -> None:
        self._kept: dict[str, tuple[float, Any]] = {}
        self._cpu: tuple[int, int] | None = None
        self._net: tuple[float, int] | None = None
        self._ear: Any = None

    def _keep(self, name: str, seconds: float, measure: Any) -> Any:
        at, value = self._kept.get(name, (-1e9, None))
        now = time.monotonic()
        if now - at >= seconds:
            value = measure()
            self._kept[name] = (now, value)
        return value

    def cpu(self) -> float | None:
        """Load of all cores, 0..1."""

        def measure() -> float | None:
            text = _read(Path("/proc/stat"))
            if text is None:
                return min(os.getloadavg()[0] / (os.cpu_count() or 1), 1.0) if hasattr(os, "getloadavg") else None
            n = [int(x) for x in text.split("\n", 1)[0].split()[1:9]]
            idle, total = n[3] + n[4], sum(n)
            old, self._cpu = self._cpu, (idle, total)
            if old is None or total == old[1]:
                return 0.0
            return min(max(1 - (idle - old[0]) / (total - old[1]), 0.0), 1.0)

        return self._keep("cpu", 0.5, measure)

    def memory(self) -> float | None:
        """Used memory, 0..1."""

        def measure() -> float | None:
            text = _read(Path("/proc/meminfo"))
            if text is None:
                return None
            kb = {k: int(v.split()[0]) for k, _, v in (line.partition(":") for line in text.splitlines())}
            return 1 - kb["MemAvailable"] / kb["MemTotal"]

        return self._keep("memory", 1, measure)

    def battery(self) -> float | None:
        """0..1, None without a battery."""

        def measure() -> float | None:
            levels = [_read(p / "capacity") for p in _batteries()]
            numbers = [int(x) for x in levels if x and x.isdigit()]
            return min(numbers) / 100 if numbers else None

        return self._keep("battery", 10, measure)

    def charging(self) -> bool | None:
        """True while the computer has mains power."""

        def measure() -> bool | None:
            if not POWER.is_dir():
                return None
            mains = [_read(p / "online") for p in POWER.iterdir() if _read(p / "type") == "Mains"]
            if mains:
                return "1" in mains
            states = [_read(p / "status") for p in _batteries()]
            return any(s in ("Charging", "Full", "Not charging") for s in states) if states else None

        return self._keep("charging", 2, measure)

    def temperature(self) -> float | None:
        """The hottest sensor, degrees Celsius."""

        def measure() -> float | None:
            if not THERMAL.is_dir():
                return None
            found = [_read(p / "temp") for p in THERMAL.glob("thermal_zone*")]
            numbers = [int(x) / 1000 for x in found if x and x.lstrip("-").isdigit()]
            return max((x for x in numbers if 0 < x < 130), default=None)

        return self._keep("temperature", 2, measure)

    def network(self) -> float | None:
        """Bytes a second, in and out, without the loopback."""

        def measure() -> float | None:
            text = _read(Path("/proc/net/dev"))
            if text is None:
                return None
            total = 0
            for line in text.splitlines()[2:]:
                name, _, rest = line.partition(":")
                if name.strip() != "lo":
                    n = rest.split()
                    total += int(n[0]) + int(n[8])
            now, old = time.monotonic(), self._net
            self._net = (now, total)
            return max(total - old[1], 0) / (now - old[0]) if old else 0.0

        return self._keep("network", 0.5, measure)

    def clock(self) -> tuple[int, int, float]:
        """Hour, minute, second, local time."""
        now = time.time()
        t = time.localtime(now)
        return t.tm_hour, t.tm_min, t.tm_sec + now % 1

    def _levels(self) -> Any:
        if self._ear is None:
            from .music import Ear

            self._ear = Ear()
        return self._ear.now()

    def bass(self) -> float:
        return self._levels().bass

    def mid(self) -> float:
        return self._levels().mid

    def high(self) -> float:
        return self._levels().high

    def beat(self) -> float:
        return self._levels().beat

    def loud(self) -> float:
        return self._levels().loud

    def close(self) -> None:
        if self._ear:
            self._ear.close()


def _batteries() -> list[Path]:
    if not POWER.is_dir():
        return []
    return [p for p in POWER.iterdir() if _read(p / "type") == "Battery" and _read(p / "scope") != "Device"]


NAMES = [n for n in vars(Senses) if not n.startswith("_") and n != "close"]
