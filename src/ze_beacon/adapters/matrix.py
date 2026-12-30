"""Matrix, with an account of its own for the lamp, a member of the rooms it shall watch.

    [matrix]          # access token: beacon secret set matrix
    server = "https://matrix.example.org"

Messages in encrypted rooms are seen as "somebody wrote", which is all the lamp needs."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote

from . import Adapter, Broken, fetch, secret

LOOK = {"scene": "pulse", "color": "0dbd8b", "for": "20s"}
KINDS = ["m.room.message", "m.room.encrypted"]
FILTER = {
    "presence": {"types": []},
    "account_data": {"types": []},
    "room": {
        "ephemeral": {"types": []},
        "account_data": {"types": []},
        "state": {"types": []},
        "timeline": {"types": KINDS, "limit": 10},
    },
}


def events_of(reply: dict[str, Any], me: str) -> list[dict[str, str]]:
    out = []
    for room in reply.get("rooms", {}).get("join", {}).values():
        for e in room.get("timeline", {}).get("events", []):
            if e.get("type") in KINDS and e.get("sender") != me:
                out.append({"source": "matrix", "app": "Matrix", "sender": str(e.get("sender", ""))[:80]})
    return out


class Listener(Adapter):
    name = "matrix"

    def run(self) -> None:
        server = str(self.settings.get("server", "")).rstrip("/")
        if not server.startswith("https://") and not server.startswith("http://127.0.0.1"):
            raise Broken('needs server = "https://..."')
        head = {"Authorization": f"Bearer {secret('matrix', self.settings)}"}
        me = fetch(f"{server}/_matrix/client/v3/account/whoami", head)["user_id"]
        sync = f"{server}/_matrix/client/v3/sync?filter={quote(json.dumps(FILTER))}"
        since = fetch(f"{sync}&timeout=0", head)["next_batch"]
        self.status = "listening"
        while not self.stop.is_set():
            reply = fetch(f"{sync}&timeout=30000&since={quote(since)}", head, timeout=50)
            since = reply["next_batch"]
            for event in events_of(reply, me):
                self.daemon.event(event, LOOK)
