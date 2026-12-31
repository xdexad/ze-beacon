"""Put the hooks into the settings of Claude Code and take them out again. Shows the change, keeps a copy, asks."""

from __future__ import annotations

import difflib
import json
import os
import shlex
import shutil
import sys
import time
from pathlib import Path
from typing import Any

from .errors import UsageError

MARK = "hook claude"
EVENTS = (
    "SessionStart",
    "UserPromptSubmit",
    "PreToolUse",
    "PostToolUse",
    "PermissionRequest",
    "Notification",
    "Stop",
    "StopFailure",
    "SubagentStart",
    "SubagentStop",
    "SessionEnd",
)


def program() -> str:
    """The full path: hooks and services do not run in the user's virtual environment."""
    here = Path(sys.argv[0]).resolve()
    if here.name.startswith("beacon") and here.exists():
        return shlex.quote(str(here))
    if found := shutil.which("beacon"):
        return shlex.quote(found)
    return f"{shlex.quote(sys.executable)} -m ze_beacon"


def command() -> str:
    return f"{program()} {MARK}"


def entry(event: str, cmd: str) -> dict[str, Any]:
    hook: dict[str, Any] = {"type": "command", "command": cmd, "timeout": 5}
    if event != "SessionEnd":  # there the session does not wait for a hook in the background
        hook["async"] = True
    return {"hooks": [hook]}


def _ours(hook: Any) -> bool:
    text = str(hook.get("command", "")) if isinstance(hook, dict) else ""
    return text.endswith(MARK) and "beacon" in text


def without(settings: dict[str, Any]) -> dict[str, Any]:
    """The settings without our hooks; everything else, also other hooks in the same group, stays."""
    out = {k: v for k, v in settings.items() if k != "hooks"}
    events = {}
    for event, groups in settings.get("hooks", {}).items():
        kept = []
        for group in groups:
            hooks = [h for h in group.get("hooks", []) if not _ours(h)]
            if hooks or not group.get("hooks"):
                kept.append({**group, "hooks": hooks} if "hooks" in group else group)
        if kept or not groups:
            events[event] = kept
    if events or ("hooks" in settings and not settings["hooks"]):
        keys = list(settings)
        out = {k: (events if k == "hooks" else settings[k]) for k in keys}
    return out


def with_ours(settings: dict[str, Any], cmd: str) -> dict[str, Any]:
    out = without(settings)
    hooks = {k: list(v) for k, v in out.get("hooks", {}).items()}
    for event in EVENTS:
        hooks.setdefault(event, []).append(entry(event, cmd))
    return {**out, "hooks": hooks}


def change(path: Path, install: bool, yes: bool, dry_run: bool) -> int:
    old_text = path.read_text() if path.exists() else ""
    try:
        settings = json.loads(old_text) if old_text.strip() else {}
        if not isinstance(settings, dict) or not isinstance(settings.get("hooks", {}), dict):
            raise ValueError("not the expected structure")
    except ValueError as e:
        raise UsageError(f"{path} is not readable as JSON ({e}). Nothing changed.") from e
    new = with_ours(settings, command()) if install else without(settings)
    if new == settings:
        print(f"{path}: nothing to change")
        return 0
    new_text = json.dumps(new, indent=2, ensure_ascii=False) + "\n"
    print("".join(difflib.unified_diff(old_text.splitlines(True), new_text.splitlines(True), str(path), "new")))
    if dry_run:
        return 0
    if not yes:
        if not sys.stdin.isatty():
            raise UsageError("nobody to ask here. Look at the change above and add --yes")
        if input(f"Write this to {path}? [y/N] ").strip().lower() not in ("y", "yes"):
            print("Nothing changed.")
            return 1
    if (path.read_text() if path.exists() else "") != old_text:
        raise UsageError(f"{path} has changed in the meantime. Nothing written, please start again")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        copy = path.with_name(f"{path.name}.{time.strftime('%Y%m%d-%H%M%S')}.beacon-backup")
        shutil.copy2(path, copy)
        print(f"The old file is kept as {copy}")
    tmp = path.with_name(path.name + ".beacon-tmp")
    tmp.unlink(missing_ok=True)
    with open(
        os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w"
    ) as f:  # others never read it, not even now
        f.write(new_text)
    if path.exists():
        shutil.copymode(path, tmp)
    tmp.replace(path.resolve() if path.is_symlink() else path)
    print("Done. New sessions use it." if install else "Removed.")
    return 0


def settings_path(project: str | None) -> Path:
    if project:
        return Path(project).resolve() / ".claude" / "settings.local.json"
    return Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude")) / "settings.json"
