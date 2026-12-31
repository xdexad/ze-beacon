"""One Beacon on one serial port."""

from __future__ import annotations

import contextlib
import errno
import itertools
import os
import queue
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

import serial
from serial.tools import list_ports

from . import paths
from .errors import AccessDenied, BeaconError, Gone, NotABeacon, Timeout
from .proto import DEFAULT_NAME, PRODUCT, PROTOCOL, fields, parse_reply


@dataclass(frozen=True)
class Port:
    path: str
    serial: str
    simulated: bool = False


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def find_ports(real: bool = True, simulated: bool = True) -> list[Port]:
    """Ports that claim to be a Beacon. The USB numbers are shared with other boards, so the product text decides here
    and the answer to "id" when the port is opened."""
    only = os.environ.get("BEACON_PORTS", "")  # "sim" or "real": leave the others alone
    real, simulated = real and only != "sim", simulated and only != "real"
    found = []
    if real:
        for p in list_ports.comports():
            # Windows does not report the product text in every case; there "id" has the only word
            if p.vid is not None and (
                p.product == PRODUCT or (p.product is None and (p.vid, p.pid) == (0x0483, 0x5740))
            ):
                found.append(Port(p.device, (p.serial_number or "").upper()))
    if simulated and paths.sim_dir().is_dir():
        for rack in paths.sim_dir().iterdir():
            if not (rack.name.isdigit() and _alive(int(rack.name))):
                continue
            for link in list(rack.iterdir()):
                with contextlib.suppress(OSError):  # one that is just pulled out must not take the others along
                    found.append(Port(str(link.resolve(strict=True)), link.name, True))
    return sorted(found, key=lambda p: (p.simulated, p.serial))


class Beacon:
    """An open connection. Commands may come from any thread; one is on the way at a time.

    on_event is called from the reading thread with the text after "!", for example "touch tap"; on_gone once when the
    board disappears.
    """

    def __init__(
        self,
        port: Port | str,
        on_event: Callable[[Beacon, str], None] | None = None,
        on_gone: Callable[[Beacon], None] | None = None,
        timeout: float = 1.0,
    ) -> None:
        self.port = port if isinstance(port, Port) else Port(port, "")
        self.on_event = on_event
        self.on_gone = on_gone
        self.timeout = timeout
        self._lock = threading.Lock()
        self._replies: queue.SimpleQueue[str | None] = queue.SimpleQueue()
        self._closing = False
        self._expect: deque[bool] = deque()  # for each answer on its way: does somebody wait for it?
        self._stale = 0  # answers that came too late and still have to be skipped
        self._tokens = itertools.count(1)
        self.gone = False
        try:
            # On Linux "exclusive" keeps a second program from mixing its lines into ours.
            self._serial = serial.Serial(self.port.path, 115200, timeout=None, write_timeout=timeout, exclusive=True)
        except serial.SerialException as e:
            raise _open_error(self.port.path, e) from e
        except Exception as e:  # termios has an error of its own when the port goes while it is opened
            raise Gone(f"cannot open {self.port.path}: {e}") from e
        self._reader = threading.Thread(target=self._read, name=f"beacon {self.port.path}", daemon=True)
        self._reader.start()
        try:
            self._sync()
            self.id = self._identify()
        except BaseException:
            self.close()
            raise
        self.serial = self.id["serial"]
        self.name = self.id["name"]

    # -- identity -----------------------------------------------------------------------------------------------------
    @property
    def label(self) -> str:
        """The name, or something unique for a board that has none yet."""
        return self.name if self.name != DEFAULT_NAME else f"beacon-{self.serial[:8]}"

    def _sync(self) -> None:
        """Skip whatever is still in the pipe: ask until our own token comes back."""
        self._expect.clear()
        token = f"s{time.monotonic_ns() % 10**9}"
        self._write(f"\nping {token}")
        end = time.monotonic() + self.timeout
        while (left := end - time.monotonic()) > 0:
            line = self._next(left)
            if line is not None and line.startswith(f"ok pong {token} "):
                return
        raise NotABeacon(f"{self.port.path} does not answer like a Beacon")

    def _identify(self) -> dict[str, str]:
        info = fields(self.command("id"))
        if info.get("product") != "ze-beacon" or not info.get("serial"):
            raise NotABeacon(f"{self.port.path} is not a Beacon")
        if info.get("proto") != str(PROTOCOL):
            raise NotABeacon(f"{self.port.path} speaks protocol {info.get('proto')}, this program speaks {PROTOCOL}")
        return info

    # -- lines --------------------------------------------------------------------------------------------------------
    def _read(self) -> None:
        buffer = b""
        try:
            while not self._closing:
                data = self._serial.read(self._serial.in_waiting or 1)
                if not data:
                    if self._closing:
                        break
                    continue
                buffer += data
                *lines, buffer = buffer.split(b"\n")
                for raw in lines:
                    line = raw.decode("ascii", "replace").strip()
                    if line.startswith("!"):
                        if self.on_event:
                            self.on_event(self, line[1:])
                    elif line:
                        try:
                            wanted = self._expect.popleft()
                        except IndexError:  # nothing on its way that we know of, or _sync() has just cleared it
                            wanted = True
                        if wanted:
                            self._replies.put(line)
                buffer = buffer[-1024:]
        except (serial.SerialException, OSError, TypeError, ValueError):
            pass  # unplugged, or closed under our feet
        if not self._closing:
            self.gone = True
            self._replies.put(None)
            if self.on_gone:
                self.on_gone(self)

    def _write(self, line: str) -> None:
        try:
            self._serial.write(line.encode("ascii") + b"\n")
        except serial.SerialTimeoutException as e:
            raise Timeout(f"{self.port.path} takes no data") from e
        except (serial.SerialException, OSError, TypeError) as e:
            self.gone = True
            raise Gone(f"{self.port.path} was unplugged") from e

    def _next(self, timeout: float) -> str | None:
        try:
            line = self._replies.get(timeout=max(timeout, 0))
        except queue.Empty:
            return None
        if line is None:
            self._replies.put(None)  # for the next one who asks
            raise Gone(f"{self.port.path} was unplugged")
        return line

    def command(self, line: str, timeout: float | None = None) -> str:
        """Send one line and return the text after "ok"."""
        with self._lock:
            if self.gone:
                raise Gone(f"{self.port.path} was unplugged")
            if self._stale:
                self._sync()
                self._stale = 0
            self._expect.append(True)
            self._write(line)
            reply = self._next(timeout or self.timeout)
            if reply is None:
                self._stale += 1
                raise Timeout(f"{self.port.path}: no answer to {line!r}")
        return parse_reply(reply, line)

    def post(self, line: str) -> bool:
        """Send without waiting for the answer, for pictures that follow each other quickly. False: left out, because the board
        is busy or behind."""
        if self.gone or self._stale or len(self._expect) > 4 or not self._lock.acquire(blocking=False):
            return False
        try:
            self._expect.append(False)
            self._write(line)
        except BeaconError:
            return False
        finally:
            self._lock.release()
        return True

    # -- comfort ------------------------------------------------------------------------------------------------------
    def status(self) -> dict[str, str]:
        return fields(self.command("status"))

    def settings(self) -> dict[str, str]:
        return fields(self.command("get all"))

    def rename(self, name: str) -> None:
        self.command(f"set name {name}")
        self.name = self.id["name"] = name

    def ping(self) -> tuple[float, int]:
        """Round trip in seconds and the clock of the board in ms."""
        start = time.perf_counter()
        reply = self.command(f"ping p{next(self._tokens)}")
        return time.perf_counter() - start, int(fields(reply)["t"])

    def align(self, clock_ms: Callable[[], float], tries: int = 5) -> float:
        """Set the scene clock of the board to ours. Returns the uncertainty in ms: half of the best round trip."""
        best = min(self.ping()[0] for _ in range(tries))
        self.command(f"time {int(clock_ms() + best * 500) & 0xFFFFFFFF}")
        return best * 500

    def close(self) -> None:
        self._closing = True
        with contextlib.suppress(Exception):
            self._serial.cancel_read()
        if threading.current_thread() is not self._reader:
            self._reader.join(1)
        with contextlib.suppress(Exception):
            self._serial.close()

    def __enter__(self) -> Beacon:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


def _open_error(path: str, e: serial.SerialException) -> BeaconError:
    text = str(e)
    if e.errno in (errno.EACCES, errno.EPERM) or "PermissionError" in text:
        return AccessDenied(f"no permission to open {path}. Run: beacon doctor")
    if "exclusively lock" in text or e.errno in (errno.EBUSY, errno.EAGAIN):
        return AccessDenied(f"{path} is in use by another program")
    return Gone(f"cannot open {path}: {text}")
