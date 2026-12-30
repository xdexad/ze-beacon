"""The text protocol of docs/PROTOCOL.md, without any port."""

from __future__ import annotations

import re

from .errors import CommandError, UsageError

PROTOCOL = 1
PRODUCT = "ZE Beacon"
DEFAULT_NAME = "beacon"
NAME = re.compile(r"[A-Za-z0-9._-]{1,24}")

COLORS = {
    "black": "000000",
    "white": "ffffff",
    "warm": "ff9a3c",
    "red": "ff1408",
    "green": "10d030",
    "blue": "1838ff",
    "gold": "ffb020",
    "orange": "ff7000",
    "amber": "ff8c00",
    "yellow": "ffd000",
    "cyan": "10c0d0",
    "violet": "8020ff",
    "pink": "ff4080",
}


def color(text: str) -> str:
    """'#ff8800', 'f80', 'FF8800' or a name -> 'ff8800'."""
    s = text.strip().lower()
    s = COLORS.get(s, s).removeprefix("#")
    if re.fullmatch(r"[0-9a-f]{3}", s):
        s = "".join(c * 2 for c in s)
    if not re.fullmatch(r"[0-9a-f]{6}", s):
        raise UsageError(f"not a colour: {text!r}. Use RRGGBB or one of {', '.join(COLORS)}")
    return s


def parse_reply(line: str, sent: str = "") -> str:
    """The text after 'ok'; raises CommandError for 'err'."""
    word, _, rest = line.partition(" ")
    if word == "ok":
        return rest
    if word == "err":
        code, _, text = rest.partition(" ")
        raise CommandError(int(code) if code.isdigit() else 0, text, sent)
    raise CommandError(0, f"strange answer {line!r}", sent)


def fields(text: str) -> dict[str, str]:
    """'a=1 b=x,y=2' -> {'a': '1', 'b': 'x,y=2'}. Words without '=' are left out."""
    return dict(p.split("=", 1) for p in text.split() if "=" in p)


def check_name(name: str) -> str:
    if not NAME.fullmatch(name):
        raise UsageError(f"not a good name: {name!r}. Use 1 to 24 of A-Z a-z 0-9 - _ .")
    return name


def params(pairs: dict[str, object]) -> str:
    """{'color': '#f80', 'speed': 60, 'n': None} -> ' color=ff8800 speed=60'."""
    out = ""
    for key, value in pairs.items():
        if value is None:
            continue
        if key in ("color", "color2"):
            value = color(str(value))
        text = str(value)
        if not re.fullmatch(r"[A-Za-z0-9._-]+", text):
            raise UsageError(f"bad value for {key}: {text!r}")
        out += f" {key}={text}"
    return out
