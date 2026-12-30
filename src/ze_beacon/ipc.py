"""The local connection between the commands and the daemon: one JSON object per line, answered by one JSON object.

Linux and macOS: a socket file in a directory only this user can enter. Windows (not tested): 127.0.0.1 with a random key
in a file of the user."""

from __future__ import annotations

import json
import os
import secrets
import socket
import socketserver
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import paths
from .errors import BeaconError

UNIX = sys.platform != "win32"
LINE_MAX = 1_000_000


def address() -> Path:
    return paths.runtime_dir() / ("daemon.sock" if UNIX else "daemon.json")


class Client:
    def __init__(self, sock: socket.socket, key: str = "") -> None:
        self._sock = sock
        self._file = sock.makefile("rwb")
        self._key = key

    def call(self, request: dict[str, Any], timeout: float = 60) -> dict[str, Any]:
        self._sock.settimeout(timeout)
        if self._key:
            request = {**request, "key": self._key}
        try:
            self._file.write(json.dumps(request).encode() + b"\n")
            self._file.flush()
            line = self._file.readline(LINE_MAX)
        except OSError as e:
            raise BeaconError(f"the daemon does not answer: {e}") from e
        if not line:
            raise BeaconError("the daemon has closed the connection")
        return json.loads(line)

    def close(self) -> None:
        self._file.close()
        self._sock.close()


def connect(timeout: float = 2.0) -> Client | None:
    """A connection to the daemon, or None when none runs."""
    path = address()
    if not path.exists():
        return None
    try:
        if UNIX:
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            sock.settimeout(timeout)
            sock.connect(str(path))
            return Client(sock)
        info = json.loads(path.read_text())
        return Client(socket.create_connection(("127.0.0.1", info["port"]), timeout), info["key"])
    except (OSError, ValueError, KeyError):
        return None


class Server:
    """Answers each connection in its own thread."""

    def __init__(self, handle: Callable[[dict[str, Any]], dict[str, Any]]) -> None:
        self._path = address()
        key = "" if UNIX else secrets.token_hex(16)

        class Handler(socketserver.StreamRequestHandler):
            def handle(self) -> None:
                while line := self.rfile.readline(LINE_MAX):
                    try:
                        request = json.loads(line)
                        if not isinstance(request, dict):
                            raise ValueError("not an object")
                        if key and not secrets.compare_digest(str(request.pop("key", "")), key):
                            raise ValueError("wrong key")
                        reply = handle(request)
                    except (ValueError, KeyError, TypeError) as e:
                        reply = {"ok": False, "error": f"bad request: {e!r}", "kind": "UsageError"}
                    try:
                        self.wfile.write(json.dumps(reply).encode() + b"\n")
                    except OSError:
                        return

        if UNIX:

            class UnixServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
                daemon_threads = True

            self._path.unlink(missing_ok=True)
            old = os.umask(0o177)
            try:
                self._server: Any = UnixServer(str(self._path), Handler)
            finally:
                os.umask(old)
        else:

            class LocalServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
                daemon_threads = True

            self._server = LocalServer(("127.0.0.1", 0), Handler)
            self._path.write_text(json.dumps({"port": self._server.server_address[1], "key": key}))
        self._thread = threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 1.0}, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._path.unlink(missing_ok=True)
