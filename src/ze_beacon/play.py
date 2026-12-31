"""Scripts that draw: beacon play candle.py, beacon play marble.lua. See docs/SCRIPTS.md.

A script has a function frame(t, i, n): the time in seconds, the number of the lamp from 0, the number of lamps. It returns the colour of
the tip and of the side, or one colour for both. Python and Lua get the same helpers.

A Lua script lives in a box: it can calculate and ask the senses, but it has no files, no network and no programs, and it
is stopped when a picture takes too long. So a Lua script from somebody else is safe to try. A Python script is a program with all your rights."""

from __future__ import annotations

import faulthandler
import math
import os
import time
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import proto
from .errors import BeaconError, UsageError
from .link import Color, Link, Stage
from .music import hsv
from .senses import NAMES, Senses

FPS = 40


class ScriptError(BeaconError):
    """The script is wrong; the text says where."""

    exit_code = 1


# ---------------------------------------------------------------- helpers for Python scripts
def rgb(r: float, g: float, b: float) -> Color:
    return r, g, b


def dim(c: Any, level: float) -> Color:
    """The same colour, darker: 0.5 looks half as bright."""
    k = min(max(level, 0.0), 1.0) ** 2.2
    r, g, b = to_color(c)
    return r * k, g * k, b * k


def mix(a: Any, b: Any, x: float) -> Color:
    x = min(max(x, 0.0), 1.0)
    p, q = to_color(a), to_color(b)
    return p[0] + (q[0] - p[0]) * x, p[1] + (q[1] - p[1]) * x, p[2] + (q[2] - p[2]) * x


def noise(x: float, seed: float = 0) -> float:
    """Smooth and random, 0..1: the same x gives the same value."""

    def at(k: int) -> float:
        v = math.sin(k * 127.1 + seed * 311.7) * 43758.5453
        return v - math.floor(v)

    k = math.floor(x)
    f = x - k
    f = f * f * (3 - 2 * f)
    return at(k) * (1 - f) + at(k + 1) * f


def to_color(c: Any) -> Color:
    if isinstance(c, str):
        h = proto.color(c)
        r, g, b = (int(h[i : i + 2], 16) / 255 for i in (0, 2, 4))
        return r, g, b
    try:
        r, g, b = c
        return float(r), float(g), float(b)
    except (TypeError, ValueError):
        raise UsageError(f"not a colour: {c!r}. Return rgb(), hsv(), a name or '#ff8800'") from None


HELPERS: dict[str, Any] = {"rgb": rgb, "hsv": hsv, "dim": dim, "mix": mix, "noise": noise}


# ---------------------------------------------------------------- the two languages
class PythonScript:
    def __init__(self, path: Path, senses: Senses) -> None:
        self.space: dict[str, Any] = {"__name__": "beacon_script", "__file__": str(path), "sense": senses, **HELPERS}
        try:
            exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), self.space)
        except Exception as e:
            raise ScriptError(_where(e, path)) from e
        self.path = path

    def has(self, name: str) -> bool:
        return callable(self.space.get(name))

    def call(self, name: str, *args: Any) -> Any:
        try:
            return self.space[name](*args)
        except Exception as e:
            raise ScriptError(_where(e, self.path)) from e

    def colors(self, value: Any) -> tuple[Color, Color]:
        if isinstance(value, tuple) and len(value) == 2:
            return to_color(value[0]), to_color(value[1])
        c = to_color(value)
        return c, c


def _where(e: Exception, path: Path) -> str:
    if isinstance(e, SyntaxError):
        return f"{path.name}, line {e.lineno}: {e.msg}"
    line = next((f.lineno for f in reversed(traceback.extract_tb(e.__traceback__)) if f.filename == str(path)), "?")
    return f"{path.name}, line {line}: {type(e).__name__}: {e}"


LUA = r"""
local hook, load, pairs, type, error, floor, sin = debug.sethook, load, pairs, type, error, math.floor, math.sin
local named, senses, print_line = ...
local env = {}
for _, name in pairs{"assert", "error", "ipairs", "next", "pairs", "select", "tonumber", "tostring", "type",
                     "math", "table", "string", "utf8"} do
  env[name] = _G[name]
end
env.print = function(...)
  local t = {}
  for i = 1, select("#", ...) do t[i] = tostring((select(i, ...))) end
  print_line(table.concat(t, "\t"))
end
env.sense = {}
for name, ask in pairs(senses) do env.sense[name] = function() return ask() end end  -- no Python object gets into the box
local function clamp(x) return x < 0 and 0 or x > 1 and 1 or x end
local function color(c)
  if type(c) == "string" then return {named(c, 1), named(c, 2), named(c, 3)} end
  if type(c) ~= "table" or type(c[1]) ~= "number" or type(c[2]) ~= "number" or type(c[3]) ~= "number" then
    error("not a colour: return rgb(), hsv(), a name or '#ff8800'", 0)
  end
  return c
end
function env.rgb(r, g, b) return {r, g, b} end
function env.hsv(h, s, v)
  h, s, v = (h % 1) * 6, clamp(s), clamp(v) ^ 2.2
  local i, f = floor(h), h - floor(h)
  local p, q, t = v * (1 - s), v * (1 - s * f), v * (1 - s * (1 - f))
  if i == 0 then return {v, t, p} elseif i == 1 then return {q, v, p} elseif i == 2 then return {p, v, t}
  elseif i == 3 then return {p, q, v} elseif i == 4 then return {t, p, v} else return {v, p, q} end
end
function env.dim(c, level)
  c = color(c)
  local k = clamp(level) ^ 2.2
  return {c[1] * k, c[2] * k, c[3] * k}
end
function env.mix(a, b, x)
  a, b, x = color(a), color(b), clamp(x)
  return {a[1] + (b[1] - a[1]) * x, a[2] + (b[2] - a[2]) * x, a[3] + (b[3] - a[3]) * x}
end
function env.noise(x, seed)
  local function at(k)
    local v = sin(k * 127.1 + (seed or 0) * 311.7) * 43758.5453
    return v - floor(v)
  end
  local k = floor(x)
  local f = x - k
  f = f * f * (3 - 2 * f)
  return at(k) * (1 - f) + at(k + 1) * f
end
local late = false
local function stop()
  late = true
  hook(stop, "", 1000)  -- whoever catches this error does not get far
  error("takes too long", 0)
end
local function guarded(f, ...)
  late = false
  hook(stop, "", 3000000)
  return f(...)
end
local pcall = pcall
local function checked(...)
  if late then error("takes too long", 0) end
  return ...
end
function env.pcall(...) return checked(pcall(...)) end
return function(text, name)
  local chunk, why = load(text, "@" .. name, "t", env)
  if not chunk then error(why, 0) end
  guarded(chunk)
  hook()
end, function(name) return type(env[name]) == "function" end, function(name, ...)
  local a, b = guarded(env[name], ...)
  hook()
  if name ~= "frame" then return end
  a = color(a)
  b = b and color(b) or a
  return a[1], a[2], a[3], b[1], b[2], b[3]
end
"""


def _plain_text(text: str) -> str:
    """No escape codes: some terminals let them write the clipboard."""
    return "".join(c if c.isprintable() or c in "\t\n" else "?" for c in text)


class Watchdog:
    """Ends this process when Lua is stuck inside one of its own functions, where no hook and no Ctrl-C reaches it. The daemon then
    gives the lamps back."""

    LIMIT = 5.0

    def __init__(self) -> None:
        self._armed = -1e9
        self.pat()

    def pat(self) -> None:
        if time.monotonic() - self._armed > 1:
            faulthandler.dump_traceback_later(self.LIMIT, exit=True)
            self._armed = time.monotonic()

    def close(self) -> None:
        faulthandler.cancel_dump_traceback_later()
        self._armed = -1e9


def _nothing(obj: Any, name: Any, setting: bool) -> Any:
    """Lua code gets no attribute of any Python object: __globals__ alone would be the way out of the box."""
    raise AttributeError("not allowed")


class LuaScript:
    def __init__(self, path: Path, senses: Senses) -> None:
        try:
            from lupa import LuaRuntime
        except ImportError:
            raise UsageError("Lua scripts need lupa: pip install 'ze-beacon[lua]'") from None
        self.path = path
        lua = LuaRuntime(
            unpack_returned_tuples=True,
            register_eval=False,
            register_builtins=False,
            max_memory=32_000_000,
            attribute_filter=_nothing,
        )

        def named(text: Any, i: int) -> float:
            return to_color(str(text))[i - 1]

        table = lua.table_from({n: self._plain(getattr(senses, n)) for n in NAMES})
        self._load, self._has, self._call = lua.execute(
            LUA, named, table, lambda text: print(_plain_text(str(text)), flush=True)
        )
        self._guard(self._load, path.read_text(encoding="utf-8"), path.name)

    @staticmethod
    def _plain(ask: Callable[[], Any]) -> Callable[[], Any]:
        return lambda *_: ask()

    def _guard(self, f: Any, *args: Any) -> Any:
        try:
            return f(*args)
        except Exception as e:
            raise ScriptError(f"{_plain_text(str(e)) or 'too much memory'} ({self.path.name})") from e

    def has(self, name: str) -> bool:
        return bool(self._has(name))

    def call(self, name: str, *args: Any) -> Any:
        return self._guard(self._call, name, *args)

    def colors(self, value: Any) -> tuple[Color, Color]:
        return tuple(value[:3]), tuple(value[3:])  # type: ignore[return-value]


def load(path: Path, senses: Senses) -> PythonScript | LuaScript:
    if not path.is_file():
        raise UsageError(f"no file {path}")
    kind = {".py": PythonScript, ".lua": LuaScript}.get(path.suffix.lower())
    if kind is None:
        raise UsageError("a script ends with .py or .lua")
    script = kind(path, senses)
    if not script.has("frame"):
        raise UsageError(f"{path.name} has no function frame(t, i, n)")
    return script


def run(file: str, on: str | None, seconds: float | None = None, quiet: bool = False) -> int:
    path = find(file)
    senses = Senses()
    dog = Watchdog() if path.suffix.lower() == ".lua" else None
    try:
        script = load(path, senses)
        if dog:
            dog.close()  # finding the lamps may take its time
        with Link() as link:
            stage = Stage(link, f"play {path.name}", on, urgent=not script.has("touch"))  # a game is not interrupted
            n = len(stage.lamps)
            if script.has("start"):
                script.call("start", n)
            if not quiet:
                print(f"{path.name} plays on {n} lamp{'s' if n != 1 else ''}. Ctrl-C ends.", flush=True)
            start = time.monotonic()
            due = start
            try:
                while (t := time.monotonic() - start) < (seconds or math.inf):
                    if dog:
                        dog.pat()
                    if script.has("touch"):
                        for spot, gesture in stage.touches():
                            script.call("touch", spot.index, gesture)
                    if not stage.draw([script.colors(script.call("frame", t, i, n)) for i in range(n)]):
                        if not quiet:
                            print("Somebody has chosen another look for the lamps.")
                        return 0
                    due = max(due + 1 / FPS, time.monotonic())
                    time.sleep(max(due - time.monotonic(), 0.001))
            except KeyboardInterrupt:
                pass
            finally:
                stage.leave()
    finally:
        if dog:
            dog.close()
        senses.close()
    return 0


def examples() -> Path:
    packed = Path(__file__).with_name("_examples")
    return packed if packed.is_dir() else Path(__file__).parents[2] / "examples"


def find(name: str) -> Path:
    """A file, or the name of an example."""
    path = Path(name)
    if path.is_file() or path.suffix or os.sep in name:
        return path
    for suffix in (".lua", ".py"):
        if (p := examples() / f"{name}{suffix}").is_file():
            return p
    known = ", ".join(sorted(p.stem for p in examples().glob("*.*") if p.suffix in (".lua", ".py")))
    raise UsageError(f"no script {name!r}. The examples: {known}")
