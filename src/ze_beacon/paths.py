"""Where things live on this machine. BEACON_RUNTIME_DIR and BEACON_CONFIG override (tests use them)."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path


def runtime_dir() -> Path:
    """A directory only this user can enter: socket, simulator ports."""
    if env := os.environ.get("BEACON_RUNTIME_DIR"):
        path = Path(env)
    elif xdg := os.environ.get("XDG_RUNTIME_DIR"):
        path = Path(xdg) / "ze-beacon"
    elif sys.platform == "win32":
        path = Path(os.environ.get("LOCALAPPDATA", tempfile.gettempdir())) / "ze-beacon" / "run"
    else:
        path = Path(tempfile.gettempdir()) / f"ze-beacon-{os.getuid()}"
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if sys.platform != "win32":
        info = path.stat()
        if info.st_uid != os.getuid():
            raise PermissionError(f"{path} belongs to someone else")
        if info.st_mode & 0o077:
            path.chmod(0o700)
    return path


def config_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home()))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "ze-beacon"


def config_file() -> Path:
    return Path(os.environ["BEACON_CONFIG"]) if "BEACON_CONFIG" in os.environ else config_dir() / "config.toml"


def sim_dir() -> Path:
    return runtime_dir() / "sim"
