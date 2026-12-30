"""Start the daemon with the user's session: a systemd user service on Linux. Written only after the user has seen it."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from .errors import BeaconError, UsageError
from .hook_install import program

NAME = "ze-beacon.service"


def unit_path() -> Path:
    import os

    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "systemd" / "user" / NAME


def unit() -> str:
    return f"""[Unit]
Description=ZE Beacon status lamps

[Service]
ExecStart={program()} daemon
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
"""


def _systemctl(*args: str) -> str:
    p = subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, timeout=30)
    if p.returncode:
        raise BeaconError(f"systemctl {' '.join(args)}: {p.stderr.strip()}")
    return p.stdout.strip()


def change(install: bool, yes: bool, dry_run: bool) -> int:
    path = unit_path()
    if sys.platform != "linux" or not shutil.which("systemctl"):
        raise UsageError(f"only systemd is supported. Let your system start this at login: {program()} daemon")
    if install:
        print(f"# {path}\n{unit()}")
        print(f"then: systemctl --user enable --now {NAME}")
    elif not path.exists():
        print("not installed")
        return 0
    else:
        print(f"systemctl --user disable --now {NAME}, and delete {path}")
    if dry_run:
        return 0
    if not yes:
        if not sys.stdin.isatty():
            raise UsageError("nobody to ask here. Look at the text above and add --yes")
        if input("Do it? [y/N] ").strip().lower() not in ("y", "yes"):
            print("Nothing changed.")
            return 1
    if install:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(unit())
        _systemctl("daemon-reload")
        _systemctl("enable", "--now", NAME)
        print("The daemon runs, now and after each login. Its log: journalctl --user -u ze-beacon")
    else:
        _systemctl("disable", "--now", NAME)
        path.unlink()
        _systemctl("daemon-reload")
        print("Removed.")
    return 0
