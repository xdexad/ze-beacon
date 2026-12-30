"""A Discord bot. It sees messages on servers it was invited to, and messages to itself.

    [discord]         # bot token: beacon secret set discord

It asks for the names of events only: without the "message content" permission Discord does not even send the texts."""

from __future__ import annotations

import json
import random
import time
from typing import Any

from . import Adapter, Broken, secret

LOOK = {"scene": "pulse", "color": "5865f2", "for": "20s"}
GATEWAY = "wss://gateway.discord.gg/?v=10&encoding=json"
INTENTS = 1 << 9 | 1 << 12  # messages on servers, direct messages; not the content
REFUSED = {4004: "the token is refused", 4013: "wrong intents", 4014: "the bot may not use these intents"}


def event_of(message: dict[str, Any], me: str) -> dict[str, str] | None:
    if message.get("t") != "MESSAGE_CREATE":
        return None
    d = message.get("d", {})
    author = d.get("author", {})
    if author.get("bot") or author.get("id") == me:
        return None
    kind = (
        "mention"
        if any(m.get("id") == me for m in d.get("mentions", []))
        else "server"
        if d.get("guild_id")
        else "direct"
    )
    return {"source": "discord", "app": "Discord", "sender": str(author.get("username", ""))[:80], "chat": kind}


class Listener(Adapter):
    name = "discord"

    def run(self) -> None:
        try:
            from websockets.exceptions import ConnectionClosed
            from websockets.sync.client import connect
        except ImportError:
            raise Broken("needs websockets: pip install 'ze-beacon[chat]'") from None
        token = secret("discord", self.settings)
        with connect(self.settings.get("server", GATEWAY), open_timeout=15, max_size=20_000_000) as ws:
            beat = json.loads(ws.recv(timeout=15))["d"]["heartbeat_interval"] / 1000
            about = {"os": "linux", "browser": "ze-beacon", "device": "ze-beacon"}
            ws.send(json.dumps({"op": 2, "d": {"token": token, "intents": INTENTS, "properties": about}}))
            due, last, me, answered = time.monotonic() + beat * random.random(), None, "", True
            try:
                while not self.stop.is_set():
                    if time.monotonic() >= due:
                        if not answered:
                            return  # the line is dead, start again
                        ws.send(json.dumps({"op": 1, "d": last}))
                        due, answered = time.monotonic() + beat, False
                    try:
                        message = json.loads(ws.recv(timeout=min(max(due - time.monotonic(), 0.01), 5)))
                    except TimeoutError:
                        continue
                    last = message.get("s") or last
                    op = message.get("op")
                    if op == 11:
                        answered = True
                    elif op == 1:
                        due = 0.0
                        answered = True
                    elif op in (7, 9):
                        return
                    elif message.get("t") == "READY":
                        me = message["d"]["user"]["id"]
                        self.status = "listening"
                    elif event := event_of(message, me):
                        self.daemon.event(event, LOOK)
            except ConnectionClosed as e:
                code = e.rcvd.code if e.rcvd else 0
                if code in REFUSED:
                    raise Broken(REFUSED[code]) from None
                raise
