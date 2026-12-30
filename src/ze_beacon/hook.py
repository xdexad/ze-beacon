"""The hook command for Claude Code. One event comes as JSON on standard input, one state goes to the daemon.

Only housekeeping fields are used: session_id, cwd, hook_event_name, notification_type, agent_id, the reason of a session's
end and whether background_tasks is empty. Prompts, answers and tool data are in the same JSON; they are not looked at, not kept,
not logged."""

from __future__ import annotations

import json
import os
import socket
import sys
import time
from typing import Any

HOUR = 3600
LONG = 0.5 * HOUR  # a long answer without tools sends no event
WAITING = {"permission_prompt", "idle_prompt", "agent_needs_input", "elicitation_dialog", "elicitation_url_dialog"}


def request(event: dict[str, Any]) -> dict[str, Any] | None:
    """What the daemon is told, or None for events that say nothing."""
    name = event.get("hook_event_name")
    session = event.get("session_id")
    if not isinstance(session, str) or not session:
        return None
    out: dict[str, Any] = {"op": "state", "source": f"claude:{session[:36]}", "kind": "claude"}
    helper = event.get("agent_id")
    if isinstance(event.get("cwd"), str):
        out["project"] = event["cwd"]
    if name == "SessionStart":
        return {**out, "state": "idle", "ttl": 12 * HOUR}
    if name in ("UserPromptSubmit", "PreToolUse", "PostToolUse"):
        # a helper that goes on working does not answer a question that someone else has asked
        by = {"unless": "waiting", "by": str(helper)[:64]} if helper else {}
        return {**out, "state": "working", "ttl": LONG, **by}
    if name == "PermissionRequest" or (name == "Notification" and event.get("notification_type") in WAITING):
        return {**out, "state": "waiting", "ttl": 12 * HOUR, "by": str(helper or "")[:64]}
    if name == "Stop":
        if event.get("background_tasks"):
            return {**out, "state": "working", "ttl": LONG}
        return {**out, "state": "done", "ttl": 300, "helpers": "none"}
    if name == "StopFailure":
        return {**out, "state": "error", "ttl": 12 * HOUR}
    if name in ("SubagentStart", "SubagentStop") and helper:
        return {
            **out,
            "state": None,
            "helper": str(helper)[:64],
            "helpers": "add" if name == "SubagentStart" else "remove",
        }
    if name == "SessionEnd":
        # "claude -p" ends at once after its answer: "done" may stay for its minutes
        return {**out, "state": "gone", **({"unless": "done", "by": "-"} if event.get("reason") == "other" else {})}
    return None


def window() -> str:
    text = os.environ.get("WINDOWID", "")
    return text if text.isdigit() else ""


def agent_pid() -> int:
    """The process of the agent: the first ancestor that is not a shell. 0 when unknown. When it is gone, so is its state:
    an agent that is killed sends no event."""
    pid = os.getppid()
    try:
        for _ in range(4):
            with open(f"/proc/{pid}/stat") as f:
                head, _, tail = f.read().rpartition(")")
            if head.partition("(")[2] not in ("sh", "bash", "dash", "zsh", "fish", "timeout"):
                return pid
            pid = int(tail.split()[1])
    except (OSError, ValueError, IndexError):
        pass
    return 0


def claude() -> None:
    started = time.time()
    message = request(json.loads(sys.stdin.buffer.read()))
    if message is None:
        return
    message["at"] = started
    if pid := agent_pid():
        message["pid"] = pid
    if w := window():
        message["window"] = w
    send(message)


def send(message: dict[str, Any]) -> bool:
    """Straight to the socket, without the rest of the package. False when no daemon runs."""
    from . import ipc

    if not ipc.UNIX:
        c = ipc.connect(0.5)
        if c is None:
            return False
        c.call(message, 1)
        return True
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(0.5)
    try:
        sock.connect(str(ipc.address()))
        sock.sendall(json.dumps(message).encode() + b"\n")
        sock.recv(65536)  # the daemon has it
        return True
    except OSError:
        return False
    finally:
        sock.close()
