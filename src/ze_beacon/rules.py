"""Rules of config.toml: what an event or a state looks like, where, and when it is quiet.

    [[rule]]
    when = { source = "notification", app = "Telegram" }
    show = { scene = "pulse", color = "#2aabee", on = "desk", for = "20s" }

    [quiet]
    from = "22:30"
    to = "07:30"
    level = 5

The first rule that fits is taken. An event is a handful of words: source, app, urgency, state, name. It never has the text of a
message in it."""

from __future__ import annotations

import datetime as dt
import fnmatch
import re
from dataclasses import dataclass
from typing import Any

from . import proto
from .errors import UsageError
from .sources import PRIORITY

LOOK_KEYS = ("color", "color2", "speed", "level", "seed", "n", "text")
SHOW_KEYS = ("scene", "state", *LOOK_KEYS, "on", "for", "nothing")
EVENT_WORDS = ("source", "app", "name", "state", "urgency", "sender", "chat", "project")
RULE_KEYS = ("when", "show", "always")
DEFAULT_FOR = 20


def seconds(value: Any) -> int:
    """'25m', '1h30m', '90', '45s' -> seconds."""
    m = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s?)?", str(value).strip())
    total = sum(int(x or 0) * f for x, f in zip(m.groups(), (3600, 60, 1), strict=True)) if m else 0
    if not 0 < total <= 86400:
        raise UsageError(f"not a time: {value!r}. Use 25m, 1h30m or 45s")
    return total


def clock(value: Any) -> dt.time:
    try:
        return dt.datetime.strptime(str(value), "%H:%M").time()
    except ValueError:
        raise UsageError(f"not a time of day: {value!r}. Use HH:MM") from None


@dataclass(frozen=True)
class Rule:
    number: int
    when: dict[str, tuple[str, ...]]
    state: str = ""  # its urgency; "" = that of the event
    look: str = ""  # protocol line; "" = the look of the state
    on: str | None = None
    lasts: int | None = None
    nothing: bool = False
    always: bool = False  # also in quiet hours and with "do not disturb"

    def fits(self, event: dict[str, Any]) -> bool:
        return all(any(_same(key, want, event.get(key)) for want in wants) for key, wants in self.when.items())


def _same(key: str, want: str, have: Any) -> bool:
    if have is None:
        return False
    a, b = want.lower(), str(have).lower()
    if any(c in a for c in "*?["):
        return fnmatch.fnmatchcase(b, a)
    # programs call themselves "Telegram Desktop" or "org.telegram.desktop"
    return a in b if key == "app" else a == b


def _parse(number: int, raw: Any) -> Rule:
    def wrong(text: str) -> UsageError:
        return UsageError(f"rule {number}: {text}")

    if not isinstance(raw, dict) or not isinstance(raw.get("when"), dict) or not isinstance(raw.get("show"), dict):
        raise wrong("a rule needs when = { ... } and show = { ... }")
    when, show = raw["when"], raw["show"]
    for key in raw:
        if key not in RULE_KEYS:
            raise wrong(f"unknown key {key!r}. There is: {', '.join(RULE_KEYS)}")
    for key in show:
        if key not in SHOW_KEYS:
            raise wrong(f"unknown key {key!r} in show. There is: {', '.join(SHOW_KEYS)}")
    if not when:
        raise wrong('an empty when fits everything. Write what it is for, or use source = "*"')
    for key in when:
        if key not in EVENT_WORDS:
            raise wrong(f"unknown key {key!r} in when. There is: {', '.join(EVENT_WORDS)}")
    if "scene" in show and "state" in show:
        raise wrong("show has a scene or a state, not both")
    state = str(show.get("state", ""))
    if state and state not in PRIORITY:
        raise wrong(f"unknown state {state!r}. There is: {', '.join(PRIORITY)}")
    try:
        params = proto.params({k: show.get(k) for k in LOOK_KEYS})
        if "scene" in show:
            look = f"scene {proto.check_name(str(show['scene']))}{params}"
        elif params:
            look = f"state {state or 'notice'}{params}"
        else:
            look = ""
        lasts = seconds(show["for"]) if "for" in show else None
    except UsageError as e:
        raise wrong(str(e)) from e
    wants = {k: tuple(str(x) for x in (v if isinstance(v, list) else [v])) for k, v in when.items()}
    on = str(show["on"]) if "on" in show else None
    return Rule(number, wants, state, look, on, lasts, bool(show.get("nothing")), bool(raw.get("always")))


def usual_rule(show: dict[str, Any]) -> Rule:
    return _parse(0, {"when": {"source": "*"}, "show": show})


@dataclass(frozen=True)
class Quiet:
    begin: dt.time
    end: dt.time
    level: int

    def active(self, now: dt.time) -> bool:
        if self.begin <= self.end:
            return self.begin <= now < self.end
        return now >= self.begin or now < self.end


class Rules:
    def __init__(self, settings: dict[str, Any]) -> None:
        raw = settings.get("rule", [])
        if not isinstance(raw, list):
            raise UsageError("write rules as [[rule]], with two brackets")
        self.rules = [_parse(i, r) for i, r in enumerate(raw, 1)]
        self.quiet: Quiet | None = None
        if q := settings.get("quiet"):
            if "from" not in q or "to" not in q:
                raise UsageError("[quiet] needs from and to")
            level = q.get("level", 5)
            if not isinstance(level, int) or not 0 <= level <= 100:
                raise UsageError("[quiet] level is 0 to 100")
            self.quiet = Quiet(clock(q["from"]), clock(q["to"]), level)

    def find(self, event: dict[str, Any]) -> Rule | None:
        return next((r for r in self.rules if r.fits(event)), None)

    def uses(self, source: str) -> bool:
        """Whether any rule could speak of this source: nobody listens to what nobody wants to know."""
        probe = {"source": source}
        return any("source" in r.when and Rule(0, {"source": r.when["source"]}).fits(probe) for r in self.rules)

    def quiet_now(self, now: dt.datetime | None = None) -> bool:
        return bool(self.quiet and self.quiet.active((now or dt.datetime.now()).time()))


EXAMPLE = """# ZE Beacon. The daemon reads this file again when it is saved.

# [agents]
# layout = "session"      # one = one lamp for all (default), session = a lamp each, project = a lamp for each folder
# on = "desk"             # only these lamps

# [groups]
# desk = ["left", "right"]

# The first rule that fits is taken. Look at names with: beacon rules --watch
[[rule]]
when = { source = "notification", app = "Telegram" }
show = { scene = "pulse", color = "#2aabee", for = "20s" }

[[rule]]
when = { source = "notification", app = ["Thunderbird", "Evolution", "Geary"] }
show = { state = "notice", color = "white", for = "15s" }

[[rule]]
when = { source = "notification", app = "Calendar" }
show = { scene = "breathe", color = "violet", for = "1m" }

[[rule]]
when = { source = "notification", urgency = "critical" }
show = { state = "waiting", for = "2m" }
always = true             # also in quiet hours

[quiet]
from = "22:30"
to = "07:30"
level = 5                 # brightness in percent; 0 = dark
"""
