"""Virtual Beacons. The picture and every answer come from the firmware's own code (firmware/core), compiled for this
computer. Each virtual board is a pseudo-terminal, so all other programs treat it like a real one."""

from __future__ import annotations

import contextlib
import ctypes
import hashlib
import os
import select
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import paths
from .errors import BeaconError

LIGHT_MAX = 262143
TOUCH_IDLE, TOUCH_FINGER = 790, 300


def firmware_dir() -> Path:
    here = Path(__file__).resolve().parent
    for path in (here / "_firmware", here.parent.parent / "firmware"):
        if (path / "core" / "beacon.c").is_file():
            return path
    raise BeaconError("the firmware sources are missing, the simulator needs them")


def _library() -> ctypes.CDLL:
    root = firmware_dir()
    sources = sorted((root / "core").glob("*.[ch]")) + sorted((root / "host").glob("*.c"))
    digest = hashlib.sha256()
    for f in sources:
        digest.update(f.name.encode() + b"\0" + f.read_bytes())
    cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "ze-beacon"
    lib = cache / f"sim-{digest.hexdigest()[:16]}{'.dll' if sys.platform == 'win32' else '.so'}"
    if not lib.exists():
        cc = os.environ.get("CC") or shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
        if not cc:
            raise BeaconError("the simulator compiles the firmware for this computer: a C compiler (cc) is needed")
        cache.mkdir(parents=True, exist_ok=True)
        tmp = lib.with_name(f"{lib.name}.{os.getpid()}.tmp")
        cmd = [cc, "-std=gnu11", "-O2", "-shared", "-fPIC", f"-I{root / 'core'}", "-o", str(tmp)]
        cmd += [str(f) for f in sources if f.suffix == ".c"]
        done = subprocess.run(cmd, capture_output=True, text=True)
        if done.returncode:
            raise BeaconError(f"the simulator does not compile:\n{done.stderr}")
        tmp.replace(lib)
    so = ctypes.CDLL(str(lib))
    so.sim_new.restype = ctypes.c_void_p
    so.sim_new.argtypes = [ctypes.c_char_p]
    so.sim_flash.restype = ctypes.POINTER(ctypes.c_uint8)
    so.sim_output.restype = ctypes.c_uint32
    for name in ("free", "reboot", "power_cut", "host", "sense", "run", "input", "output", "light", "picture", "ask"):
        getattr(so, f"sim_{name}").argtypes = [ctypes.c_void_p] + {
            "power_cut": [ctypes.c_int32],
            "host": [ctypes.c_int] * 3,
            "sense": [ctypes.c_int] * 2,
            "run": [ctypes.c_uint32],
            "input": [ctypes.c_char_p, ctypes.c_uint32],
            "output": [ctypes.c_char_p, ctypes.c_uint32],
            "light": [ctypes.POINTER(ctypes.c_uint32)],
            "picture": [ctypes.POINTER(ctypes.c_uint16)],
        }.get(name, [])
    so.sim_flash.argtypes = so.sim_skip.argtypes = [ctypes.c_void_p]
    so.sim_skip.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    return so


_so: ctypes.CDLL | None = None
_so_lock = threading.Lock()


def library() -> ctypes.CDLL:
    global _so
    with _so_lock:
        if _so is None:
            _so = _library()
        return _so


class SimBoard:
    """One virtual board, driven by hand: time passes only in run()."""

    def __init__(self, serial: str, host: bool = True) -> None:
        self.so = library()
        self.serial = serial
        self._p = self.so.sim_new(serial.encode())
        self.touch_raw, self.temp = TOUCH_IDLE, 27
        self.host(host, False, host)

    def host(self, mounted: bool, suspended: bool = False, port_open: bool = False) -> None:
        self.so.sim_host(self._p, mounted, suspended, port_open)

    def sense(self, touch_raw: int | None = None, temp: int | None = None) -> None:
        self.touch_raw = self.touch_raw if touch_raw is None else touch_raw
        self.temp = self.temp if temp is None else temp
        self.so.sim_sense(self._p, self.touch_raw, self.temp)

    def run(self, ms: int) -> None:
        self.so.sim_run(self._p, ms)

    def input(self, data: bytes) -> None:
        self.so.sim_input(self._p, data, len(data))

    def output(self) -> bytes:
        buf = ctypes.create_string_buffer(8192)
        n = self.so.sim_output(self._p, buf, 8192)
        return buf.raw[:n]

    def ask(self, line: str) -> str:
        self.input(line.encode() + b"\n")
        return self.output().decode().strip()

    def light(self) -> tuple[int, ...]:
        out = (ctypes.c_uint32 * 6)()
        self.so.sim_light(self._p, out)
        return tuple(out)

    def picture(self) -> tuple[int, ...]:
        """What the scene draws, perceived values 0..65535, before brightness and colour correction."""
        out = (ctypes.c_uint16 * 6)()
        self.so.sim_picture(self._p, out)
        return tuple(out)

    def request(self) -> int:
        return self.so.sim_ask(self._p)

    def reboot(self) -> None:
        self.so.sim_reboot(self._p)

    def power_cut(self, operations: int) -> None:
        self.so.sim_power_cut(self._p, operations)

    def __del__(self) -> None:
        if getattr(self, "_p", None):
            self.so.sim_free(self._p)
            self._p = None


def sim_serial(i: int) -> str:
    return f"51{i:06X}5EAC0053494D3031"[:24].ljust(24, "0")


def sim_name(serial: str) -> str:
    return f"sim-{int(serial[2:8], 16)}"


class Rack:
    """A rack of virtual boards on pseudo-terminals, found by find_ports() like real ones."""

    def __init__(self, count: int, first: int = 1) -> None:
        if sys.platform == "win32":
            raise BeaconError("the simulator needs pseudo-terminals, Windows has none")
        self.boards: dict[str, SimBoard] = {}
        self._ptys: dict[str, int] = {}
        self._links: dict[str, Path] = {}
        self._open: dict[str, bool] = {}
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._clock = time.monotonic()
        self._touch_until: dict[str, float] = {}
        # One directory per process: the links of a rack that was killed must not lead to someone's new terminal.
        self._dir = paths.sim_dir() / str(os.getpid())
        self._dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        for i in range(first, first + count):
            self.plug(sim_serial(i))

    def plug(self, serial: str) -> None:
        import tty

        with self._lock:
            master, slave = os.openpty()
            tty.setraw(slave)
            os.set_blocking(master, False)
            path = os.ttyname(slave)
            os.close(slave)  # from now on "nobody has it open" can be seen on the master side
            link = self._dir / serial
            link.unlink(missing_ok=True)
            link.symlink_to(path)
            board = self.boards.get(serial)
            if board is None:
                board = self.boards[serial] = SimBoard(serial)
                board.run(6000)  # past the start show of a fresh board
                board.input(f"set name {sim_name(serial)}\n".encode())
                board.output()
            else:
                board.reboot()
            board.host(True, False, False)
            self._ptys[serial] = master
            self._links[serial] = link
            self._open[serial] = False

    def unplug(self, serial: str) -> None:
        with self._lock:
            master = self._ptys.pop(serial)
            self._links.pop(serial).unlink(missing_ok=True)
            os.close(master)

    def plugged(self, serial: str) -> bool:
        return serial in self._ptys

    def touch(self, serial: str, seconds: float = 0.15) -> None:
        with self._lock:
            self._touch_until[serial] = time.monotonic() + seconds

    def step(self) -> None:
        now = time.monotonic()
        ms = int((now - self._clock) * 100) * 10
        self._clock += ms / 1000
        ms = min(ms, 1000)
        with self._lock:
            for serial, master in list(self._ptys.items()):
                board = self.boards[serial]
                self._serve(serial, master, board)
                until = self._touch_until.get(serial, 0)
                board.sense(TOUCH_FINGER if now < until else TOUCH_IDLE)
                board.run(ms)
                self._flush(master, board)
                if request := board.request():
                    self.unplug(serial)  # the boot loader is not simulated: the board just goes and comes back
                    if request in (1, 2):
                        self.plug(serial)

    def _serve(self, serial: str, master: int, board: SimBoard) -> None:
        poll = select.poll()
        poll.register(master, select.POLLIN)
        events = poll.poll(0)
        flags = events[0][1] if events else 0
        is_open = not flags & select.POLLHUP
        if is_open != self._open[serial]:
            self._open[serial] = is_open
            board.host(True, False, is_open)
        if flags & select.POLLIN:
            try:
                board.input(os.read(master, 4096))
            except OSError:
                return

    @staticmethod
    def _flush(master: int, board: SimBoard) -> None:
        if data := board.output():
            try:
                os.write(master, data)
            except OSError:
                pass  # nobody reads: a real port would drop it, too

    def start(self) -> Rack:
        """Run in the background, 100 times a second, and answer at once when a command arrives."""

        def loop() -> None:
            while not self._stop.is_set():
                self.step()
                with self._lock:
                    fds = [m for s, m in self._ptys.items() if self._open[s]]
                try:
                    select.select(fds, [], [], 0.01) if fds else time.sleep(0.01)
                except (OSError, ValueError):
                    pass

        self._clock = time.monotonic()
        self._thread = threading.Thread(target=loop, name="sim", daemon=True)
        self._thread.start()
        return self

    def close(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(2)
        for serial in list(self._ptys):
            self.unplug(serial)
        with contextlib.suppress(OSError):
            self._dir.rmdir()

    def __enter__(self) -> Rack:
        return self.start()

    def __exit__(self, *_: object) -> None:
        self.close()


def screen_rgb(light: tuple[int, ...], gain: tuple[float, float, float] = (1.0, 0.45, 1.0)) -> tuple[int, int, int]:
    """Light of one LED (three channels) -> sRGB for a screen. Undoes the colour correction and lifts the dark end,
    because a terminal cell is never as bright as a lamp."""
    out = []
    for v, g in zip(light, gain, strict=True):
        x = min(v / LIGHT_MAX / g * 2.0, 1.0)  # the factory limit is half of the full light
        out.append(round(255 * x ** (1 / 2.4)))
    return out[0], out[1], out[2]


def draw(rack: Rack, columns: int = 5) -> str:
    """The rack as text: per board the tip above the side, two half blocks."""
    rows = []
    boards = list(rack.boards.items())
    for start in range(0, len(boards), columns):
        line1 = line2 = line3 = ""
        for serial, b in boards[start : start + columns]:
            if not rack.plugged(serial):
                line1 += "              "
                line2 += "  (unplugged) "
                line3 += "              "
                continue
            light = b.light()
            t, s = screen_rgb(light[:3]), screen_rgb(light[3:])
            tip = f"\x1b[48;2;{t[0]};{t[1]};{t[2]}m"
            side = f"\x1b[48;2;{s[0]};{s[1]};{s[2]}m"
            line1 += f"  {tip}          \x1b[0m  "
            line2 += f"  {side}          \x1b[0m  "
            line3 += f"  {sim_name(serial):<12}"
        rows += [line1, line1, line2, line3, ""]
    return "\n".join(rows)
