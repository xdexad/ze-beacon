"""POST /event on 127.0.0.1, for Home Assistant, Grafana and scripts. Off until [webhook] is in config.toml; needs a token.

    curl -H "Authorization: Bearer $TOKEN" -d '{"source": "grafana", "state": "error", "ttl": 600}' http://127.0.0.1:8765/event

The body is one of: a state (source, state, ttl, on), a scene (scene, color, speed, ..., on), or an event for the rules (any
words)."""

from __future__ import annotations

import json
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from .. import proto
from ..errors import BeaconError
from ..rules import LOOK_KEYS
from . import Adapter, Broken, secret

BODY_MAX = 4096


def act(daemon: Any, body: Any) -> dict[str, Any]:
    """Also used by MQTT. Only light: no names, no settings, no flashing."""
    if not isinstance(body, dict):
        return {"ok": False, "error": "send a JSON object"}
    on = str(body["on"]) if body.get("on") else None
    try:
        if "scene" in body:
            line = f"scene {proto.check_name(str(body['scene']))}" + proto.params({k: body.get(k) for k in LOOK_KEYS})
            return daemon.handle({"op": "show", "line": line, "on": on})
        if "state" in body:
            source = f"web:{str(body.get('source') or 'webhook')[:60]}"
            request = {"op": "state", "source": source, "kind": str(body.get("source") or "webhook")[:60], "on": on}
            return daemon.handle({**request, "state": body["state"], "ttl": float(body.get("ttl") or 300)})
        return daemon.handle({"op": "event", "event": {"source": "webhook", **body}})
    except (BeaconError, ValueError, TypeError, OverflowError) as e:
        return {"ok": False, "error": str(e)}


class Listener(Adapter):
    name = "webhook"

    def run(self) -> None:
        token = secret("webhook", self.settings)
        if len(token) < 16:
            raise Broken("the token is too short, take 16 characters or more")
        daemon = self.daemon

        class Handler(BaseHTTPRequestHandler):
            timeout = 5

            def do_POST(self) -> None:
                if self.path != "/event":
                    return self._say(404, {"ok": False, "error": "only POST /event"})
                given = self.headers.get("Authorization", "").removeprefix("Bearer ").strip()
                if not secrets.compare_digest(given.encode(), token.encode()):
                    return self._say(401, {"ok": False, "error": "wrong token"})
                size = self.headers.get("Content-Length", "")
                if not size.isdigit() or int(size) > BODY_MAX:
                    return self._say(413, {"ok": False, "error": f"at most {BODY_MAX} bytes"})
                try:
                    body = json.loads(self.rfile.read(int(size)))
                except (ValueError, RecursionError):
                    return self._say(400, {"ok": False, "error": "not JSON"})
                reply = act(daemon, body)
                return self._say(
                    200 if reply.get("ok") else 400, {k: reply[k] for k in ("ok", "error", "rule") if k in reply}
                )

            def do_GET(self) -> None:
                self._say(404, {"ok": False, "error": "only POST /event"})

            def _say(self, code: int, reply: dict[str, Any]) -> None:
                data = json.dumps(reply).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *_: Any) -> None:
                pass

        port = int(self.settings.get("port", 8765))
        try:
            server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        except OSError:
            raise Broken(f"port {port} is taken. Choose another: [webhook] port = 8766") from None
        server.daemon_threads = True
        server.timeout = 1
        self.port = server.server_address[1]
        self.status = f"listening on 127.0.0.1:{self.port}"
        with server:
            while not self.stop.is_set():
                server.handle_request()
