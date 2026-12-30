"""A Telegram bot. It sees only what is sent to the bot itself and to groups it is a member of, not your private chats: for these take
the desktop notifications.

    [telegram]        # token: beacon secret set telegram"""

from __future__ import annotations

from typing import Any

from . import Adapter, fetch, secret

LOOK = {"scene": "pulse", "color": "2aabee", "for": "20s"}


def event_of(update: dict[str, Any]) -> dict[str, str] | None:
    """Who and what kind of chat. The text is in the same data and is left there."""
    message = update.get("message") or update.get("channel_post")
    if not isinstance(message, dict):
        return None
    sender = message.get("from") or message.get("sender_chat") or {}
    who = str(sender.get("username") or sender.get("first_name") or sender.get("title") or "")
    return {
        "source": "telegram",
        "app": "Telegram",
        "sender": who[:80],
        "chat": str(message.get("chat", {}).get("type", "")),
    }


class Listener(Adapter):
    name = "telegram"

    def run(self) -> None:
        base = f"{self.settings.get('server', 'https://api.telegram.org')}/bot{secret('telegram', self.settings)}"
        # what has come while nobody listened is old news
        old = fetch(f"{base}/getUpdates?offset=-1&timeout=0")["result"]
        offset = old[-1]["update_id"] + 1 if old else 0
        self.status = "listening"
        while not self.stop.is_set():
            wait = int(self.settings.get("wait", 50))
            for update in fetch(f"{base}/getUpdates?offset={offset}&timeout={wait}", timeout=wait + 15)["result"]:
                offset = update["update_id"] + 1
                if event := event_of(update):
                    self.daemon.event(event, LOOK)
