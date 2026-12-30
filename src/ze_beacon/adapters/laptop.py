"""The computer itself: battery low or full, mains power in or out, too hot.

[laptop]
low = 15        # percent
hot = 95        # degrees Celsius"""

from __future__ import annotations

import time

from ..senses import Senses
from . import Adapter, Broken

LOOKS = {
    "battery low": {"state": "notice", "color": "red", "for": "1m"},
    "battery full": {"state": "notice", "color": "green", "for": "10s"},
    "power in": {"scene": "breathe", "color": "green", "for": "4s"},
    "power out": {"scene": "breathe", "color": "amber", "for": "4s"},
    "hot": {"state": "notice", "color": "orange", "for": "30s"},
}
AGAIN = 300.0  # seconds until the same trouble is told again


class Listener(Adapter):
    name = "laptop"

    def run(self) -> None:
        senses = Senses()
        if senses.battery() is None and senses.temperature() is None:
            raise Broken("no battery and no temperature sensor found")
        self.status = "watching"
        told: dict[str, float] = {}
        power, level = senses.charging(), senses.battery()
        while not self.stop.wait(3):
            was_power, power = power, senses.charging()
            was_level, level = level, senses.battery()
            heat = senses.temperature()
            now = []
            if power is not None and was_power is not None and power != was_power:
                now.append("power in" if power else "power out")
            if level is not None:
                if level * 100 <= self.settings.get("low", 15) and not power:
                    now.append("battery low")
                elif level >= 0.99 and power and was_level is not None and was_level < 0.99:
                    now.append("battery full")
            if heat is not None and heat >= self.settings.get("hot", 95):
                now.append("hot")
            for name in now:
                again = 0 if name.startswith("power") else AGAIN
                if time.monotonic() - told.get(name, -1e9) >= again:
                    told[name] = time.monotonic()
                    self.daemon.event({"source": "laptop", "name": name}, LOOKS[name])
