"""Bring a window to the front, where the desktop allows it.

A desktop on Wayland does not let one program raise the window of another, and there is no clean way around it; there this
does nothing. On X11 it uses wmctrl or xdotool when one is installed."""

from __future__ import annotations

import os
import shutil
import subprocess


def can_raise() -> bool:
    return os.environ.get("XDG_SESSION_TYPE") == "x11" and bool(shutil.which("xdotool") or shutil.which("wmctrl"))


def current_window() -> str:
    """The X11 window the calling program lives in, set by most terminals. Empty when unknown."""
    text = os.environ.get("WINDOWID", "")
    return text if text.isdigit() else ""


def raise_window(window: str) -> bool:
    if not window.isdigit() or not can_raise():
        return False
    if tool := shutil.which("xdotool"):
        cmd = [tool, "windowactivate", window]
    else:
        cmd = [shutil.which("wmctrl") or "wmctrl", "-i", "-a", hex(int(window))]
    try:
        return subprocess.run(cmd, capture_output=True, timeout=3).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False
