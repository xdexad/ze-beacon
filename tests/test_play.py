"""Music and scripts: the numbers, the Lua box, lamps that are taken and given back."""

from __future__ import annotations

import itertools
import math
import subprocess
import sys

import pytest
from test_daemon import shows, until

from ze_beacon import ipc, play
from ze_beacon.daemon import Daemon
from ze_beacon.errors import UsageError
from ze_beacon.link import Link, Stage
from ze_beacon.senses import NAMES, Senses
from ze_beacon.sim import Rack

BEACON = [sys.executable, "-m", "ze_beacon"]


@pytest.fixture
def served(own_world):
    with Rack(3) as rack:
        d = Daemon(settings={}).start()
        server = ipc.Server(d.handle)
        until(lambda: len(d.lamps) == 3, why="lamps")
        try:
            yield rack, d
        finally:
            server.close()
            d.close()


# ---------------------------------------------------------------- the stage
def test_a_program_draws_and_leaves(served):
    rack, _d = served
    with Link() as link:
        assert not link.own
        stage = Stage(link, "test", None)
        assert [s.index for s in stage.lamps] == [0, 1, 2]
        assert stage.draw([((1, 0, 0), (0, 0, 1))] * 3)
        until(lambda: shows(rack, 2)["show"] == "frame", why="frame")
        until(lambda: shows(rack, 2)["tip"] == "ff0000" and shows(rack, 2)["side"] == "0000ff", why="colours")
        stage.leave()
        until(lambda: shows(rack, 2)["show"] == "base", why="back")
        assert not stage.draw([((1, 0, 0), (0, 0, 1))] * 3)


def test_urgent_states_come_through(served):
    rack, d = served
    with Link() as link:
        stage = Stage(link, "test", None)

        def drawing(state):
            stage.draw([((0, 1, 0), (0, 1, 0))] * 3)
            return shows(rack, 1)["show"] == state

        until(lambda: drawing("frame"), why="frame")
        d.handle({"op": "state", "source": "a", "state": "working"})
        d.handle({"op": "state", "source": "b", "state": "waiting", "on": "sim-1"})
        until(lambda: drawing("state") and shows(rack, 1)["scene"].startswith("waiting"), why="waiting")
        assert shows(rack, 2)["show"] == "frame"
        d.handle({"op": "state", "source": "b", "state": "gone"})
        until(lambda: drawing("frame"), why="frame again")


def test_a_hand_on_the_switch_wins(served):
    rack, d = served
    with Link() as link:
        stage = Stage(link, "test", None)
        assert stage.draw([((0, 1, 0), (0, 1, 0))] * 3)
        d.handle({"op": "show", "line": "scene ocean"})
        assert not stage.draw([((0, 1, 0), (0, 1, 0))] * 3)
        until(lambda: shows(rack, 1)["scene"] == "ocean", why="ocean")


def test_a_dark_lamp_plays_and_is_dark_again(served):
    rack, d = served
    d.handle({"op": "show", "line": "off", "on": "sim-1"})
    with Link() as link:
        stage = Stage(link, "test", None)
        until(lambda: stage.draw([((0, 1, 0), (0, 1, 0))] * 3) and shows(rack, 1)["on"] == "1", why="on")
        stage.leave()
        until(lambda: shows(rack, 1)["on"] == "0", why="off again")
        assert shows(rack, 2)["on"] == "1"


def test_a_program_that_dies_gives_the_lamps_back(served):
    _, d = served
    with Link() as link:
        Stage(link, "test", None)
        d._drawn["test"] -= 10
        until(lambda: not d.live, why="given back")


# ---------------------------------------------------------------- scripts
def script(tmp_path, name, text):
    p = tmp_path / name
    p.write_text(text)
    return p


@pytest.mark.parametrize(
    "path", sorted(p for p in play.examples().glob("*.*") if p.suffix in (".py", ".lua")), ids=lambda p: p.name
)
def test_every_example_draws(path, monkeypatch):
    if path.suffix == ".lua":
        pytest.importorskip("lupa")
    for ear in ("bass", "mid", "high", "beat", "loud"):
        monkeypatch.setattr(Senses, ear, lambda self: 0.5)
    s = play.load(path, Senses())
    for n in (1, 2, 15):
        if s.has("start"):
            s.call("start", n)
        for k in range(200):
            if s.has("touch") and k % 7 == 0:
                s.call("touch", k % n, ("down", "up", "tap")[k % 3])
            for i in range(n):
                for color in s.colors(s.call("frame", k * 0.31, i, n)):
                    assert len(color) == 3 and all(math.isfinite(x) and -0.01 <= x <= 1.01 for x in color)


@pytest.mark.parametrize("kind", ["py", "lua"])
def test_both_languages_have_the_same_helpers(tmp_path, kind):
    calls = [
        "hsv(0.1, 0.8, 0.7)",
        "hsv(0.9, 1, 1)",
        "rgb(0.1, 0.2, 0.3)",
        "dim('gold', 0.5)",
        "mix('red', '#00ff00', 0.25)",
    ]
    calls.append("rgb(noise(1.7), noise(3.2, 5), noise(0))")
    if kind == "py":
        text = "def frame(t, i, n):\n    return [" + ", ".join(calls) + "][i]\n"
    else:
        pytest.importorskip("lupa")
        text = "function frame(t, i, n) return ({" + ", ".join(calls) + "})[i + 1] end"
    s = play.load(script(tmp_path, f"x.{kind}", text), Senses())
    got = [s.colors(s.call("frame", 0, i, 1))[0] for i in range(len(calls))]
    expected = [eval(c, dict(play.HELPERS)) for c in calls]
    for a, b in zip(got, expected, strict=True):
        assert a == pytest.approx(b, abs=1e-9)


@pytest.mark.parametrize(
    "code",
    [
        "os.execute('true')",
        "io.open('/etc/passwd')",
        "require('os')",
        "load('return 1')",
        "dofile('/etc/passwd')",
        "debug.getregistry()",
        "python.eval('1')",
        "package.loadlib('x', 'y')",
        "sense.cpu.__self__.x()",
        "sense.cpu.__globals__.x()",
        "getmetatable('').x()",
        "local ok, e = pcall(dim, 'no colour', 1) e.__traceback__.x()",
        "local ok, e = pcall(sense.cpu, 1, 2) sense.cpu.func_globals.x()",
        "debug.sethook()",
        "print(sense.cpu.x)",
        "while true do end",
        "pcall(function() while true do end end) while true do end",
        "while true do pcall(function() while true do end end) end",
        "local t = {} for i = 1, 1e9 do t[i] = i end",
        "string.rep('x', 1e9)",
    ],
)
def test_the_lua_box(tmp_path, code):
    pytest.importorskip("lupa")
    s = play.load(script(tmp_path, "x.lua", f"function frame(t, i, n) {code} return 'red' end"), Senses())
    with pytest.raises(play.ScriptError):
        s.call("frame", 0, 0, 1)


@pytest.mark.parametrize(
    ("name", "text", "why"),
    [
        ("a.py", "def frame(t, i, n:\n", "a.py, line 1"),
        ("a.py", "x = 1\ny = z\n", "a.py, line 2: NameError"),
        ("a.py", "x = 1\n", "no function frame"),
        ("a.lua", "function frame(", "a.lua:1"),
        ("a.lua", "x = 1", "no function frame"),
        ("a.txt", "", "ends with .py or .lua"),
    ],
)
def test_mistakes_in_scripts_are_explained(tmp_path, name, text, why):
    if name.endswith("lua"):
        pytest.importorskip("lupa")
    with pytest.raises((UsageError, play.ScriptError), match=why.replace("(", r"\(")):
        play.load(script(tmp_path, name, text), Senses())


def test_play_from_the_command_line(served, tmp_path):
    rack, _ = served
    path = script(tmp_path, "blue.py", "def frame(t, i, n):\n    return 'blue' if t < 0.5 else 1 / 0\n")
    p = subprocess.run([*BEACON, "play", str(path)], capture_output=True, text=True, timeout=20)
    assert p.returncode == 1 and "blue.py, line 2: ZeroDivisionError" in p.stderr
    until(lambda: shows(rack, 1)["show"] == "base", why="given back")
    p = subprocess.run([*BEACON, "play", "no-such"], capture_output=True, text=True, timeout=20)
    assert p.returncode == 2 and "marble" in p.stderr


def test_senses():
    s = Senses()
    for name in NAMES:
        if name not in ("bass", "mid", "high", "beat", "loud"):
            getattr(s, name)()
    if sys.platform == "linux":
        assert 0 <= s.cpu() <= 1 and 0 < s.memory() < 1 and len(s.clock()) == 3


# ---------------------------------------------------------------- music
def test_the_analyser_hears_beats_and_tones():
    np = pytest.importorskip("numpy")
    from ze_beacon.music import HOP, RATE, Analyser

    def play_it(signal):
        a = Analyser()
        return [a.feed(signal[k : k + HOP]) for k in range(0, len(signal) - HOP, HOP)]

    t = np.arange(RATE * 8) / RATE
    kick = np.sin(2 * np.pi * 60 * t) * np.exp(-((t * 2) % 1) * 12)  # 120 beats a minute
    levels = play_it(0.3 * kick + 0.02 * np.sin(2 * np.pi * 3000 * t))
    beats = sum(1 for a, b in itertools.pairwise(levels) if b.beat > a.beat + 0.3)
    assert 13 <= beats <= 16
    quiet = play_it(0.003 * kick)  # the volume does not matter
    assert max(x.bass for x in quiet) > 0.8
    treble = play_it(0.2 * np.sin(2 * np.pi * 6000 * t))[-1]
    assert treble.high > 0.9 and treble.bands.index(max(treble.bands)) >= 13
    silence = play_it(np.zeros(RATE * 2))[-1]
    assert silence.silent > 1.9 and silence.bass == silence.high == silence.beat == 0


@pytest.mark.parametrize("n", [1, 2, 15])
def test_music_pictures(n):
    from ze_beacon.music import MODES, Levels

    for picture in MODES.values():
        for v in (0.0, 0.5, 1.0):
            x = Levels(v, v, v, v, v, [v] * 16)
            frame = picture(x, 100.0, n, [x] * 5)
            assert len(frame) == n and all(0 <= c <= 1 for pair in frame for color in pair for c in color)


def test_music_from_standard_input(served):
    pytest.importorskip("numpy")
    rack, _ = served
    code = (
        "import math,struct,sys,time\n"
        "for k in range(120):\n"
        "    s=[int(12000*math.sin(2*math.pi*70*(k*512+j)/22050)) for j in range(512)]\n"
        "    sys.stdout.buffer.write(struct.pack('<512h',*s)); sys.stdout.flush(); time.sleep(0.02)\n"
    )
    source = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE)
    p = subprocess.Popen([*BEACON, "music", "--stdin", "-q"], stdin=source.stdout)
    until(lambda: shows(rack, 1)["show"] == "frame", why="music on the lamps")
    source.kill()
    source.wait()
    assert p.wait(5) == 0
    until(lambda: shows(rack, 1)["show"] == "base", why="given back")
