"""New mail, by IMAP IDLE: the server speaks up, nobody polls. The mailbox is opened for reading only.

    [imap]            # password, best one for this app only: beacon secret set imap
    host = "imap.example.org"
    user = "me@example.org"
    folder = "INBOX"

The sender is asked for only when a rule looks at it. Subject and text are never fetched."""

from __future__ import annotations

import email.utils
import imaplib
import re
import select
import ssl
import time
from email.parser import BytesHeaderParser
from typing import Any

from . import Adapter, Broken, secret

LOOK = {"state": "notice", "color": "white", "for": "20s"}
RENEW = 25 * 60  # servers end an IDLE after 30 minutes


class Listener(Adapter):
    name = "imap"

    def run(self) -> None:
        host, user = self.settings.get("host"), self.settings.get("user")
        if not host or not user:
            raise Broken("needs host and user")
        password = secret("imap", self.settings)
        box = self._connect(str(host))
        try:
            try:
                box.login(str(user), password)
            except imaplib.IMAP4.abort:
                raise  # the line broke, that says nothing about the password
            except imaplib.IMAP4.error:
                raise Broken("the server refuses user or password") from None
            if "IDLE" not in box.capabilities:
                raise Broken("this server cannot IDLE")
            folder = str(self.settings.get("folder", "INBOX")).replace('"', "")
            kind, data = box.select(f'"{folder}"', readonly=True)
            if kind != "OK":
                raise Broken(f"no folder {folder}")
            count = int(data[0] or 0)
            self.status = "listening"
            while not self.stop.is_set():
                old, count = self._idle(box, count)
                for number in range(old + 1, count + 1):
                    self.daemon.event({"source": "mail", "app": "Mail", **self._sender(box, number)}, LOOK)
        finally:
            try:
                box.logout()
            except Exception:
                pass

    def _connect(self, host: str) -> imaplib.IMAP4:
        port = int(self.settings.get("port", 993))
        if host in ("127.0.0.1", "localhost") and self.settings.get("plain"):  # a bridge on this computer
            return imaplib.IMAP4(host, port, timeout=30)
        return imaplib.IMAP4_SSL(host, port, ssl_context=ssl.create_default_context(), timeout=30)

    def _idle(self, box: imaplib.IMAP4, count: int) -> tuple[int, int]:
        """Wait until the number of messages changes. Returns how many of the old ones are left, and how many there are."""
        tag = box._new_tag()  # type: ignore[attr-defined]
        box.send(tag + b" IDLE\r\n")
        if not box.readline().startswith(b"+"):
            raise ConnectionError("no IDLE")
        now = count

        def take(line: bytes) -> bool:
            nonlocal count, now
            if not line:
                raise ConnectionError("closed")
            if m := re.match(rb"\* (\d+) EXISTS", line):
                now = int(m[1])
            elif re.match(rb"\* \d+ EXPUNGE", line):
                count, now = count - 1, now - 1
            else:
                return False
            return True

        end = time.monotonic() + RENEW
        while time.monotonic() < end and not self.stop.is_set():
            if self._ready(box) and take(box.readline()):
                break
        box.send(b"DONE\r\n")
        while not (line := box.readline()).startswith(tag):
            take(line)
        return max(count, 0), now

    @staticmethod
    def _ready(box: imaplib.IMAP4) -> bool:
        sock = box.socket()
        if isinstance(sock, ssl.SSLSocket) and sock.pending():
            return True
        return bool(select.select([sock], [], [], 2)[0])

    def _sender(self, box: imaplib.IMAP4, number: int) -> dict[str, str]:
        if not any("sender" in r.when for r in self.daemon.rules.rules):
            return {}
        _, data = box.fetch(str(number), "(BODY.PEEK[HEADER.FIELDS (FROM)])")
        raw: Any = next((x[1] for x in data if isinstance(x, tuple)), b"")
        return {"sender": email.utils.parseaddr(str(BytesHeaderParser().parsebytes(raw)["From"]))[1][:80]}
