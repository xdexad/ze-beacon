"""Flashing. Only a Beacon is ever touched: the ROM loader of the STM32C071 is told apart from other ST loaders by its
version and its memory list, and every step names the board by its serial number."""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import time
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from .device import Beacon, Port, find_ports
from .errors import BeaconError, NotFound, UsageError

DFU_ID = "0483:df11"
FLASH = 0x08000000
IMAGE_MAX = 120 * 1024  # the last four pages hold a pattern and the settings
LINE = re.compile(
    r'Found DFU: \[([0-9a-f:]+)\] ver=([0-9a-f]+),.*?path="([^"]+)", alt=(\d+), name="([^"]*)", serial="([^"]*)"'
)


@dataclass
class Loader:
    serial: str
    path: str
    version: str
    alts: dict[int, str] = field(default_factory=dict)

    @property
    def is_beacon(self) -> bool:
        """STM32C071: loader 2.20 with OTP and ENGI areas and 64 pages of 2 KB. Everything else is refused."""
        names = " ".join(self.alts.values())
        return (
            self.version == "0220"
            and "OTP Memory" in names
            and "ENGI Bytes" in names
            and re.search(r"@Internal Flash\s*/0x08000000/64\*0*2Kg", names) is not None
        )


@dataclass
class Outcome:
    serial: str
    ok: bool
    text: str
    first: bool = False  # a new board: it has to be unplugged once


def dfu_util() -> str:
    tool = shutil.which("dfu-util")
    if not tool:
        raise BeaconError("dfu-util is missing. Ubuntu: sudo apt install dfu-util")
    text = subprocess.run([tool, "--version"], capture_output=True, text=True).stdout
    m = re.search(r"dfu-util (\d+)\.(\d+)", text)
    if m and (int(m[1]), int(m[2])) < (0, 9):
        raise BeaconError(f"dfu-util {m[1]}.{m[2]} is too old, 0.9 or newer is needed")
    return tool


def parse_loaders(text: str) -> list[Loader]:
    found: dict[str, Loader] = {}
    for usb_id, version, path, alt, name, serial in LINE.findall(text):
        if usb_id == DFU_ID:
            found.setdefault(path, Loader(serial, path, version)).alts[int(alt)] = name
    return list(found.values())


def loaders() -> list[Loader]:
    done = subprocess.run([dfu_util(), "-d", DFU_ID, "-l"], capture_output=True, text=True)
    if f"Cannot open DFU device {DFU_ID}" in done.stderr + done.stdout and not LINE.search(done.stdout):
        raise BeaconError("a boot loader is there, but this user may not open it. Run: beacon doctor")
    return parse_loaders(done.stdout)


def image_file(path: str | None) -> Path:
    here = Path(__file__).resolve().parent
    if path:
        candidates = [Path(path)]
    else:
        candidates = [
            Path("firmware/build/ze_beacon.bin"),
            here.parent.parent / "firmware/build/ze_beacon.bin",
            here / "_firmware/ze_beacon.bin",
        ]
    for c in candidates:
        if c.is_file():
            return c
    raise NotFound(f"no firmware image at {candidates[0]}. Build one: make -C firmware")


def check_image(data: bytes) -> str:
    """Refuse what cannot be a Beacon image. Returns the build number, the CRC that "id" shows."""
    if not 1024 < len(data) <= IMAGE_MAX:
        raise UsageError(f"the image has {len(data)} bytes, 1 KB to {IMAGE_MAX // 1024} KB is possible")
    stack, reset = int.from_bytes(data[:4], "little"), int.from_bytes(data[4:8], "little")
    if not 0x20000000 < stack <= 0x20006000 or not FLASH < reset < FLASH + len(data) or not reset & 1:
        raise UsageError("this file is no firmware for an STM32C071")
    if b"ze-beacon" not in data:
        raise UsageError("this file is no ZE Beacon firmware")
    return f"{zlib.crc32(data):08x}"


def _dfu(args: list[str], timeout: float = 60) -> str:
    try:
        done = subprocess.run([dfu_util(), "-d", DFU_ID, *args], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        raise BeaconError("dfu-util hangs") from e
    return done.stdout + done.stderr


def _wait(what: Callable[[], object], seconds: float) -> object | None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if hit := what():
            return hit
        time.sleep(0.2)
    return None


def write(loader: Loader, image: Path, say: Callable[[str], None]) -> None:
    """Write and read back. The option bytes and the settings pages are never touched."""
    if not loader.is_beacon:
        raise BeaconError(f"{loader.serial} is not a Beacon")
    size = image.stat().st_size
    # the path as well as the serial: ROM serials are short, two boards could share one
    select = ["-S", loader.serial, "-p", loader.path, "-a", "0"]
    say("writing")
    log = _dfu([*select, "-s", f"{FLASH:#010x}", "-D", str(image)])
    if "File downloaded successfully" not in log:
        raise BeaconError(f"writing failed: {log.strip().splitlines()[-1] if log.strip() else 'no output'}")
    say("reading back")
    with tempfile.TemporaryDirectory() as tmp:
        back = Path(tmp) / "back.bin"
        log = _dfu([*select, "-s", f"{FLASH:#010x}:{size}", "-U", str(back)])
        if not back.exists() or back.read_bytes()[:size] != image.read_bytes():
            raise BeaconError("the board holds something else than the image. Flash it again")


def leave(loader: Loader) -> None:
    """Start the firmware. dfu-util ends with an error message here, because the board is gone."""
    with tempfile.TemporaryDirectory() as tmp:
        _dfu(
            [
                "-S",
                loader.serial,
                "-p",
                loader.path,
                "-a",
                "0",
                "-s",
                f"{FLASH:#010x}:leave",
                "-Z",
                "8",
                "-U",
                str(Path(tmp) / "x"),
            ],
            20,
        )


def to_loader(port: Port) -> Loader | None:
    """Ask a running Beacon to go to its boot loader and find it there."""
    before = {x.path for x in loaders()}
    with Beacon(port) as b:
        b.command("dfu")
    fresh = _wait(lambda: [x for x in loaders() if x.path not in before], 8)
    return fresh[0] if isinstance(fresh, list) else None


def targets(on: str | None, everything: bool) -> tuple[list[Port], list[Loader], list[Loader]]:
    """Running boards, boards in the loader, and foreign devices in a loader."""
    ports = [p for p in find_ports(simulated=False)]
    found = loaders()
    mine, foreign = [x for x in found if x.is_beacon], [x for x in found if not x.is_beacon]
    if on and on != "all":
        words = [w.strip().upper() for w in on.split(",")]
        named = []
        for p in ports:
            name = ""
            if not any(p.serial.startswith(w) for w in words):
                with Beacon(p) as b:
                    name = b.name.upper()
            if name in words or any(p.serial.startswith(w) for w in words):
                named.append(p)
        ports, mine = named, [x for x in mine if x.serial.upper() in words]
    elif not everything:
        if mine:
            ports = []  # boards that wait in the loader come first
        elif len(ports) > 1:
            raise UsageError("several Beacons run here. Name one with --on, or use --all")
    return ports, mine, foreign
