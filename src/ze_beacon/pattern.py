"""Patterns of the user: a few steps of light that the board keeps and plays by itself, without a computer.

One step a line, or several with semicolons:

    # tip   side   fade  hold      (milliseconds)
    red     green  300   700
    green   red    300   700
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .errors import UsageError
from .proto import COLORS, color

STEPS = 20
LONGEST = 60000
NAMES = {v: k for k, v in reversed(COLORS.items())}

READY = {
    "newyear": """
        # red and green change places, then gold and blue, then a small firework
        red     green   250  650
        green   red     250  650
        red     green   250  650
        green   red     250  650
        gold    blue    250  650
        blue    gold    250  650
        gold    blue    250  650
        blue    gold    250  650
        dark    dark    400  200
        white   dark     80  120
        gold    white    80  250
        orange  gold    300  100
        dark    red     600  100
        dark    dark    500  300
    """,
    "lights": """
        # the old light chain: one colour after the other
        red     dark    120  480
        dark    red     120  480
        green   dark    120  480
        dark    green   120  480
        blue    dark    120  480
        dark    blue    120  480
        gold    dark    120  480
        dark    gold    120  480
    """,
    "glow": """
        # slow and quiet
        warm    red     2500 1500
        gold    green   2500 1500
        warm    blue    2500 1500
        gold    violet  2500 1500
    """,
}


@dataclass(frozen=True)
class Step:
    tip: str
    side: str
    fade: int
    hold: int

    @property
    def line(self) -> str:
        return f"{self.tip} {self.side} {self.fade} {self.hold}"


def parse(text: str) -> list[Step]:
    steps = []
    for part in re.split(r"[;\n]", text):
        part = re.sub(r"(^|\s)#(\s.*)?$", "", part).strip()  # "# words" is a remark, "#ff8800" a colour
        if not part:
            continue
        words = part.split()
        if len(words) != 4 or not (words[2].isdecimal() and words[3].isdecimal()):
            raise UsageError(f"not a step: {part!r}. Use: tip side fade hold, for example: red green 300 700")
        tip, side = (color("black" if w.lower() in ("dark", "off") else w) for w in words[:2])
        fade, hold = int(words[2]), int(words[3])
        if max(fade, hold) > LONGEST or fade + hold < 50:
            raise UsageError(f"bad times in {part!r}: 0 to {LONGEST} ms each, together 50 or more")
        steps.append(Step(tip, side, fade, hold))
    if not 1 <= len(steps) <= STEPS:
        raise UsageError(f"{len(steps)} steps; a board keeps 1 to {STEPS}")
    return steps


def find(what: str) -> list[Step]:
    """A ready one, a file, or the steps themselves."""
    if what in READY:
        return parse(READY[what])
    if len(what.split()) >= 4:
        return parse(what)
    path = Path(what).expanduser()
    if not path.is_file():
        raise UsageError(f"no file {what!r}, and no ready pattern either. Ready are: {', '.join(READY)}")
    try:
        return parse(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as e:
        raise UsageError(f"{path} cannot be read as text: {type(e).__name__}") from None


def commands(steps: list[Step]) -> list[str]:
    return ["pattern new", *(f"pattern add {s.line}" for s in steps), "pattern run"]


def text(lines: list[str]) -> str:
    """Answers of the board -> a file for parse()."""
    out = [f"{'# tip':<9} {'side':<9} {'fade':>5} {'hold':>5}"]
    for line in lines:
        tip, side, fade, hold = line.split()
        tip, side = ("dark" if c == "000000" else NAMES.get(c, c) for c in (tip, side))
        out.append(f"{tip:<9} {side:<9} {fade:>5} {hold:>5}")
    return "\n".join(out)
