"""An MCP server on standard input and output, so that an agent can use the lamps itself: "beacon mcp".

It is a thin layer over the same requests the command line uses. It cannot flash, save, rename or change settings."""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from typing import Any

from . import __version__, proto
from .errors import BeaconError, UsageError
from .sources import PRIORITY

VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
WHO = {"type": "string", "description": "A lamp's name, serial number, group, or 'all' (default)."}
COLOR = {"type": "string", "description": "RRGGBB or a name such as warm, gold, red."}


def _schema(required: list[str], **properties: Any) -> dict[str, Any]:
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


TOOLS = [
    {
        "name": "list_beacons",
        "description": "List the ZE Beacon status lamps on this computer and what they show.",
        "inputSchema": _schema([]),
    },
    {
        "name": "set_state",
        "description": "Show the user a status on a lamp. The state ends by itself after ttl seconds; send it again to keep it.",
        "inputSchema": _schema(
            ["state"],
            state={"type": "string", "enum": [*PRIORITY, "clear"]},
            ttl={"type": "integer", "minimum": 1, "maximum": 86400, "description": "Seconds, default 300."},
            on=WHO,
        ),
    },
    {
        "name": "set_scene",
        "description": "Start a light scene, for example candle, aurora, garland, ocean, solid.",
        "inputSchema": _schema(
            ["scene"],
            scene={"type": "string"},
            color=COLOR,
            speed={"type": "integer", "minimum": 10, "maximum": 400, "description": "Percent."},
            on=WHO,
        ),
    },
    {
        "name": "notify",
        "description": "Let a lamp knock softly to get the user's attention. No text is shown.",
        "inputSchema": _schema(
            [],
            color=COLOR,
            seconds={"type": "integer", "minimum": 1, "maximum": 600, "description": "Default 20."},
            on=WHO,
        ),
    },
]


class Server:
    def __init__(self, call: Callable[[dict[str, Any]], dict[str, Any]]) -> None:
        self.call = call

    def tool(self, name: str, a: dict[str, Any]) -> str:
        on = str(a["on"]) if a.get("on") else None
        if name == "list_beacons":
            boards = self.call({"op": "list"})["boards"]
            rows = [
                f"{b['name']} ({b['serial']}): {b.get('status', {}).get('scene', b.get('error', '?'))}" for b in boards
            ]
            return "\n".join(rows) or "No Beacon is plugged in."
        if name == "set_state":
            state = a.get("state")
            if state not in (*PRIORITY, "clear"):
                raise UsageError(f"unknown state {state!r}")
            gone = state == "clear"
            self.call(
                {
                    "op": "state",
                    "source": "mcp",
                    "state": "gone" if gone else state,
                    "ttl": int(a.get("ttl", 300)),
                    "on": on,
                }
            )
            return f"The lamp shows: {state}"
        if name == "set_scene":
            line = f"scene {proto.check_name(str(a.get('scene', '')))}" + proto.params(
                {"color": a.get("color"), "speed": a.get("speed")}
            )
            self.call({"op": "show", "line": line, "on": on})
            return f"Started: {a['scene']}"
        if name == "notify":
            look = "state notice" + proto.params({"color": a.get("color")})
            self.call(
                {
                    "op": "state",
                    "source": "mcp:notify",
                    "state": "notice",
                    "ttl": int(a.get("seconds", 20)),
                    "on": on,
                    "look": look,
                }
            )
            return "The lamp knocks."
        raise UsageError(f"unknown tool {name!r}")

    def answer(self, m: Any) -> dict[str, Any] | None:
        if not isinstance(m, dict) or m.get("jsonrpc") != "2.0" or not isinstance(m.get("method"), str):
            return _error(m.get("id") if isinstance(m, dict) else None, -32600, "invalid request")
        if "id" not in m:
            return None  # a notification
        method, params = m["method"], m.get("params") or {}
        if method == "initialize":
            wish = params.get("protocolVersion")
            return _result(
                m,
                {
                    "protocolVersion": wish if wish in VERSIONS else VERSIONS[0],
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "ze-beacon", "version": __version__},
                },
            )
        if method == "ping":
            return _result(m, {})
        if method == "tools/list":
            return _result(m, {"tools": TOOLS})
        if method == "tools/call":
            try:
                text, bad = self.tool(str(params.get("name")), params.get("arguments") or {}), False
            except (BeaconError, ValueError, TypeError, KeyError) as e:
                text, bad = str(e), True
            return _result(m, {"content": [{"type": "text", "text": text}], "isError": bad})
        return _error(m["id"], -32601, f"no method {method}")

    def serve(self) -> None:
        for line in sys.stdin.buffer:
            if not line.strip():
                continue
            try:
                reply = self.answer(json.loads(line))
            except ValueError:
                reply = _error(None, -32700, "parse error")
            if reply is not None:
                sys.stdout.write(json.dumps(reply) + "\n")
                sys.stdout.flush()


def _result(m: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": m["id"], "result": result}


def _error(id_: Any, code: int, text: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": id_, "error": {"code": code, "message": text}}
