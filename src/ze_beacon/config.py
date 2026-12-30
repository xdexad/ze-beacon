"""Two files: config.toml belongs to the user and is only read; fleet.json holds what the program learns (the order of
the boards from "beacon arrange", groups made on the command line)."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

from . import paths
from .errors import UsageError

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib


def load() -> dict[str, Any]:
    path = paths.config_file()
    try:
        with open(path, "rb") as f:
            return tomllib.load(f)
    except FileNotFoundError:
        return {}
    except tomllib.TOMLDecodeError as e:
        raise UsageError(f"{path}: {e}") from e


def stamp() -> object:
    """Changes when config.toml changes."""
    try:
        s = paths.config_file().stat()
        return s.st_mtime_ns, s.st_size, s.st_ino
    except OSError:
        return None


def _fleet_file() -> Path:
    return paths.config_file().with_name("fleet.json")


def load_fleet() -> dict[str, Any]:
    try:
        data = json.loads(_fleet_file().read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        data = {}
    return {"order": list(data.get("order", [])), "groups": dict(data.get("groups", {}))}


def save_fleet(data: dict[str, Any]) -> Path:
    path = _fleet_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    tmp.replace(path)
    return path


def groups() -> dict[str, list[str]]:
    """Groups of both files; the user's file wins."""
    out = {k: list(v) for k, v in load_fleet()["groups"].items()}
    out.update({k: [str(x) for x in v] for k, v in load().get("groups", {}).items()})
    return out
