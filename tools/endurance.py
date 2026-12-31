"""Hours of ordinary life in one go: python tools/endurance.py --minutes 60, or with --real for a board that is plugged in.

Simulated: a daemon with 15 virtual boards; scenes, states, frames, and boards that come and go. Real: one board, commands without a
break, dark all the time. Prints one line a minute and the verdict."""

from __future__ import annotations

import argparse
import os
import random
import re
import subprocess
import sys
import tempfile
import time
from collections import Counter


def rss_kb(pid: int) -> int:
    with open(f"/proc/{pid}/statm") as f:
        return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") // 1024


def simulated(minutes: float, count: int) -> int:
    os.environ["BEACON_PORTS"] = "sim"
    os.environ["BEACON_RUNTIME_DIR"] = tempfile.mkdtemp(prefix="beacon-endurance-")
    os.environ["BEACON_CONFIG"] = os.path.join(os.environ["BEACON_RUNTIME_DIR"], "config.toml")
    from ze_beacon import ipc
    from ze_beacon.sim import Rack, sim_serial

    chance = random.Random(1)
    with Rack(count) as rack:
        daemon = subprocess.Popen([sys.executable, "-m", "ze_beacon", "daemon"], stderr=subprocess.PIPE, text=True)
        try:
            while (c := ipc.connect()) is None:
                time.sleep(0.1)
            time.sleep(3)
            start = time.monotonic()
            report, first, requests, bad, away = start + 60, 0, 0, 0, None
            scenes = [
                "garland",
                "classic",
                "tree",
                "snow",
                "candle",
                "champagne",
                "fireworks",
                "aurora",
                "ocean",
                "wave",
                "chase",
                "rainbow",
            ]
            while time.monotonic() - start < minutes * 60:
                kind = chance.random()
                if kind < 0.2:
                    m = {"op": "show", "line": "scene " + chance.choice(scenes)}
                elif kind < 0.6:
                    state = chance.choice(["working", "waiting", "done", "error", "gone"])
                    m = {
                        "op": "state",
                        "source": f"s{chance.randrange(30)}",
                        "state": state,
                        "ttl": chance.randint(1, 60),
                    }
                elif kind < 0.9:
                    m = {"op": "list"}
                else:
                    m = {"op": "event", "event": {"app": f"a{chance.randrange(1000)}"}}
                requests += 1
                reply = c.call(m)
                if not reply.get("ok"):
                    bad += 1
                    print(f"failed: {m} -> {reply.get('error')}", flush=True)
                if chance.random() < 0.02:
                    if away:
                        rack.plug(away)
                        away = None
                    else:
                        away = sim_serial(chance.randint(1, count))
                        rack.unplug(away)
                if time.monotonic() > report:
                    report += 60
                    kb = rss_kb(daemon.pid)
                    first = first or kb
                    print(
                        f"{(time.monotonic() - start) / 60:5.0f} min  {requests} requests, {bad} failed, {kb} KB",
                        flush=True,
                    )
                time.sleep(0.05)
            if away:
                rack.plug(away)
            time.sleep(4)
            rows = c.call({"op": "list"})["boards"]
            here = sum("status" in r for r in rows)
            growth = rss_kb(daemon.pid) - first
            print(
                f"end: {here} of {count} boards answer, {bad} failed requests, memory {growth:+} KB since the first minute"
            )
            return 0 if here == count and not bad and growth < 4000 else 1
        finally:
            daemon.terminate()
            log = daemon.communicate(timeout=10)[1]
            trouble = [x.split(" ", 2)[2] for x in log.splitlines() if " WARNING " in x or " ERROR " in x]
            for text, n in Counter(re.sub(r"sim-\d+|/dev/\S+", "*", x) for x in trouble).most_common(10):
                print(f"log, {n} times: {text}")


def real(minutes: float) -> int:
    from ze_beacon.device import Beacon, find_ports

    ports = find_ports(simulated=False)
    if len(ports) != 1:
        print(f"needs exactly one board, found {len(ports)}")
        return 2
    chance = random.Random(2)
    with Beacon(ports[0]) as b:
        before = b.status()
        try:
            b.command("bright 0")
            start = time.monotonic()
            report, commands, slowest = start + 60, 0, 0.0
            while time.monotonic() - start < minutes * 60:
                kind = chance.random()
                line = (
                    "status"
                    if kind < 0.3
                    else f"frame {chance.randrange(1 << 24):06x} {chance.randrange(1 << 24):06x}"
                    if kind < 0.8
                    else "scene " + chance.choice(["garland", "fireworks", "aurora", "wave"])
                    if kind < 0.95
                    else "state working ttl=5"
                )
                t = time.perf_counter()
                b.command(line)
                slowest = max(slowest, time.perf_counter() - t)
                commands += 1
                if time.monotonic() > report:
                    report += 60
                    print(
                        f"{(time.monotonic() - start) / 60:5.0f} min  {commands} commands, slowest {slowest * 1000:.1f} ms",
                        flush=True,
                    )
                time.sleep(0.02)
            after = b.status()
            lived = int(after["uptime_ms"]) - int(before["uptime_ms"])
            print(
                f"end: {commands} commands, none lost, no restart: {lived > minutes * 60000 * 0.99}, {after['temp_c']} C"
            )
            return 0 if lived > minutes * 60000 * 0.99 else 1
        finally:
            b.command("clear")
            b.command(f"bright {before['bright']}")
            b.command("off" if before["on"] == "0" else "on")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--minutes", type=float, default=60)
    p.add_argument("--count", type=int, default=15)
    p.add_argument("--real", action="store_true")
    a = p.parse_args()
    sys.exit(real(a.minutes) if a.real else simulated(a.minutes, a.count))
