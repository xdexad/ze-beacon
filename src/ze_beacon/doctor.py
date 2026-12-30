"""Look at everything that commonly goes wrong, and say what to do. Changes nothing."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

from serial.tools import list_ports

from . import __version__, config, flash, ipc, paths
from .device import Beacon, find_ports
from .errors import BeaconError
from .proto import PRODUCT

UDEV = """# ZE Beacon: serial port and boot loader for the user at the screen
SUBSYSTEM=="tty", ATTRS{product}=="ZE Beacon", TAG+="uaccess", ENV{ID_MM_DEVICE_IGNORE}="1"
SUBSYSTEM=="usb", ATTRS{idVendor}=="0483", ATTRS{idProduct}=="df11", TAG+="uaccess"
"""
UDEV_FILE = "/etc/udev/rules.d/70-ze-beacon.rules"


class Report:
    def __init__(self) -> None:
        self.rows: list[tuple[str, str, str]] = []

    def add(self, level: str, text: str, hint: str = "") -> None:
        self.rows.append((level, text, hint))


def run(as_json: bool = False) -> int:
    r = Report()
    r.add("ok", f"beacon {__version__}, Python {sys.version.split()[0]}, {sys.platform}")
    for check in (_config, _daemon, _ports, _loader, _modem_manager, _hubs):
        try:
            check(r)
        except (BeaconError, OSError, subprocess.SubprocessError) as e:
            r.add("bad", f"{check.__name__.strip('_')}: {e}")
    if as_json:
        print(json.dumps([dict(zip(("level", "text", "hint"), row, strict=True)) for row in r.rows]))
    else:
        for level, text, hint in r.rows:
            print({"ok": "  ok   ", "note": "  note ", "bad": "  BAD  "}[level] + text)
            for line in hint.splitlines():
                print("         " + line)
    return 1 if any(level == "bad" for level, _, _ in r.rows) else 0


def _config(r: Report) -> None:
    path = paths.config_file()
    config.load()
    r.add("ok", f"configuration {path}" + ("" if path.exists() else " (none yet, that is fine)"))


def _daemon(r: Report) -> None:
    c = ipc.connect()
    if not c:
        r.add(
            "note",
            "the daemon does not run",
            "Single commands work without it. Shows and agents need it: beacon daemon",
        )
        return
    info = c.call({"op": "version"})
    c.close()
    if info["version"] == __version__:
        r.add("ok", f"the daemon runs, process {info['pid']}")
    else:
        r.add("bad", f"the daemon is version {info['version']}", "Restart it: beacon daemon --stop, then beacon daemon")


def _permission_hint(path: str) -> str:
    if sys.platform != "linux":
        return ""
    return (
        "Either join the group of the port and log in again:\n"
        f"  sudo usermod -aG {_group(path)} $USER\n"
        f"or put these lines into {UDEV_FILE} and plug the board in again:\n{UDEV}"
    )


def _group(path: str) -> str:
    try:
        import grp

        return grp.getgrgid(os.stat(path).st_gid).gr_name
    except (KeyError, OSError, ImportError):
        return "dialout"


def _ports(r: Report) -> None:
    ports = find_ports()
    if not ports:
        r.add("note", "no Beacon is plugged in", "Try the simulator: beacon sim --count 15")
    image = None
    try:
        image = flash.check_image(flash.image_file(None).read_bytes())
    except BeaconError:
        pass
    c = ipc.connect()
    if c:
        boards = c.call({"op": "list"})
        c.close()
        found = [(b["name"], b["port"], b["build"], b["simulated"]) for b in boards["boards"]]
        problems = boards["errors"]
    else:
        found, problems = [], {}
        for p in ports:
            if sys.platform != "win32" and not os.access(p.path, os.R_OK | os.W_OK):
                r.add("bad", f"no permission for {p.path}", _permission_hint(p.path))
                continue
            try:
                with Beacon(p) as b:
                    found.append((b.label, p.path, b.id.get("build", ""), p.simulated))
            except BeaconError as e:
                problems[p.path] = str(e)
    for name, path, build, simulated in found:
        old = image and not simulated and build != image
        r.add(
            "note" if old else "ok",
            f"{name} on {path}" + (f" runs build {build}, the image here is {image}" if old else ""),
            "Update it with: beacon flash --all" if old else "",
        )
    for path, why in problems.items():
        r.add("bad", f"{path}: {why}")
    same = [n for n, k in Counter(n for n, *_ in found).items() if k > 1]
    if same:
        r.add(
            "note",
            f"several boards share a name: {', '.join(same)}",
            "beacon identify, then beacon name <serial> <name>",
        )
    others = [p.device for p in list_ports.comports() if (p.vid, p.pid) == (0x0483, 0x5740) and p.product != PRODUCT]
    if others:
        r.add("note", f"other boards with the same USB numbers are left alone: {', '.join(others)}")


def _loader(r: Report) -> None:
    if not shutil.which("dfu-util"):
        r.add("note", "dfu-util is missing, only flashing needs it", "Ubuntu: sudo apt install dfu-util")
        return
    try:
        found = flash.loaders()
    except BeaconError as e:
        r.add("bad", str(e), _permission_hint(""))
        return
    mine = [x for x in found if x.is_beacon]
    r.add(
        "ok",
        "dfu-util is there" + (f", {len(mine)} Beacons wait in the boot loader: beacon flash --all" if mine else ""),
    )


def _modem_manager(r: Report) -> None:
    if sys.platform != "linux" or not shutil.which("systemctl"):
        return
    state = subprocess.run(["systemctl", "is-active", "ModemManager"], capture_output=True, text=True, timeout=5)
    if state.stdout.strip() == "active":
        r.add(
            "note",
            "ModemManager looks at every new serial port for some seconds",
            f"The Beacon ignores it. If a new board is busy at first, put this into {UDEV_FILE}:\n{UDEV}",
        )


def _hubs(r: Report) -> None:
    """Boards behind a hub without its own supply: 100 mA are asked for each, such a hub has 400 mA to give."""
    if sys.platform != "linux":
        return
    behind: Counter[str] = Counter()
    for p in list_ports.comports():
        if p.product == PRODUCT and p.location and "." in p.location:
            behind[p.location.split(":")[0].rpartition(".")[0]] += 1
    for hub, count in behind.items():
        base = Path("/sys/bus/usb/devices") / hub
        try:
            own_supply = bool(int((base / "bmAttributes").read_text().strip(), 16) & 0x40)
        except (OSError, ValueError):
            continue
        if own_supply or count <= 4:
            r.add("ok", f"{count} on hub {hub}, which {'has' if own_supply else 'has not'} its own supply")
        else:
            r.add(
                "bad", f"{count} Beacons on hub {hub} without its own supply", "Four are the limit. Use a powered hub."
            )
