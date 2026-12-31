"""Slack in Socket Mode: an app of your own workspace that is a member of the channels it shall watch.

    [slack]           # app-level token (xapp-...): beacon secret set slack

The app needs Socket Mode and the bot events message.channels, message.im or app_mention."""

from __future__ import annotations

import json
from typing import Any

from . import Adapter, Broken, Trouble, fetch, secret

REFUSED = ("invalid_auth", "not_authed", "account_inactive", "token_revoked", "token_expired", "missing_scope")
REFUSED += ("not_allowed_token_type", "no_permission", "access_denied")
LOOK = {"scene": "pulse", "color": "e01e5a", "for": "20s"}


def event_of(envelope: dict[str, Any]) -> dict[str, str] | None:
    if envelope.get("type") != "events_api":
        return None
    e = envelope.get("payload", {}).get("event", {})
    if e.get("type") not in ("message", "app_mention") or e.get("subtype") or e.get("bot_id"):
        return None
    kind = "mention" if e["type"] == "app_mention" else str(e.get("channel_type", ""))
    return {"source": "slack", "app": "Slack", "sender": str(e.get("user", ""))[:80], "chat": kind}


class Listener(Adapter):
    name = "slack"

    def run(self) -> None:
        try:
            from websockets.sync.client import connect
        except ImportError:
            raise Broken("needs websockets: pip install 'ze-beacon[chat]'") from None
        head = {"Authorization": f"Bearer {secret('slack', self.settings)}"}
        reply = fetch(f"{self.settings.get('server', 'https://slack.com')}/api/apps.connections.open", head, body={})
        if not reply.get("ok"):
            why = str(reply.get("error"))[:40]
            raise (Broken if why in REFUSED else Trouble)(f"Slack says {why}")
        with connect(reply["url"], open_timeout=15) as ws:
            self.status = "listening"
            while not self.stop.is_set():
                try:
                    envelope = json.loads(ws.recv(timeout=5))
                except TimeoutError:
                    continue
                if envelope.get("type") == "disconnect":
                    return  # Slack renews the connection from time to time
                if "envelope_id" in envelope:
                    ws.send(json.dumps({"envelope_id": envelope["envelope_id"]}))
                if event := event_of(envelope):
                    self.daemon.event(event, LOOK)
