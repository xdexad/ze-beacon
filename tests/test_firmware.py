"""The firmware's own code, run on the PC."""

from __future__ import annotations

import random

import pytest

from ze_beacon import pattern
from ze_beacon.proto import fields
from ze_beacon.sim import LIGHT_MAX, TOUCH_FINGER, TOUCH_IDLE, SimBoard

FESTIVE = ["garland", "classic", "tree", "snow", "candle", "champagne", "fireworks", "aurora", "custom"]


def give(board, text):
    for line in pattern.commands(pattern.parse(text)):
        assert board.ask(line).startswith("ok"), line


def names(board, what):
    return board.ask(what).split()[1:]


def status(board):
    return fields(board.ask("status"))


def tap(board, ms=120):
    board.sense(TOUCH_FINGER)
    board.run(ms)
    board.sense(TOUCH_IDLE)


# ---------------------------------------------------------------- protocol
def test_every_command_answers_one_line(board):
    for line in ["id", "status", "scenes", "states", "help", "get all", "get name", "ping x", "bright 50", "off", "on",
                 "clear", "events on", "events off", "time 5", "rgb all 102030", "frame 000000 ffffff", "scene candle",
                 "state done", "save", "factory", "selftest", "set limit 40"]:  # fmt: skip
        answer = board.ask(line)
        assert answer.startswith("ok"), (line, answer)
        assert "\n" not in answer


@pytest.mark.parametrize(
    "line",
    ["AT", "AT+GCAP", "ATZ", "status2", "scene", "scene nope", "scene garland speed=9", "scene garland speed=401",
     "scene garland what=1", "scene working", "state garland", "state working ttl=0", "state working ttl=86401",
     "rgb", "rgb top ffffff", "rgb all fffff", "rgb all gggggg", "rgb all ffffff -1", "rgb all ffffff 0 ttl=5 x",
     "bright 101", "bright -1", "bright", "set", "set name", "set name bad/name", "set name " + "x" * 25, "set limit 0",
     "set gain 1,2", "set gain 1,2,300", "set scene nope", "set color 1", "get nothing", "time -1", "time 4294967296",
     "dfu now", "reboot now", "frame 0 0", "scene morse text=a/b", "scene morse text=" + "a" * 25,
     "a b c d e f g h i j k l m n o p q r s"],
)  # fmt: skip
def test_wrong_text_changes_nothing(board, line):
    before = board.ask("get all"), {k: v for k, v in status(board).items() if k in ("show", "scene", "bright", "on")}
    answer = board.ask(line)
    assert answer.startswith("err "), answer
    after = board.ask("get all"), {k: v for k, v in status(board).items() if k in ("show", "scene", "bright", "on")}
    assert after == before


def test_garbage(board):
    rng = random.Random(1)
    words = b"scene rgb set state time = , ttl color all garland \x00 \xff \x7f 99999999999 -1 # nam dfuu".split()
    before = board.ask("get all")
    for _ in range(3000):
        if rng.random() < 0.5:
            data = bytes(rng.randrange(256) for _ in range(rng.randrange(400)))
        else:
            data = b" ".join(rng.choice(words) for _ in range(rng.randrange(30)))
        board.input(data + b"\n")
        for line in board.output().split(b"\r\n"):
            assert line == b"" or line.startswith((b"ok", b"err "))
        assert board.request() == 0
    assert board.ask("get all") == before


def test_echoed_answers_are_not_answered(board):
    """A terminal in its default mode sends our answers back. That must not become an endless talk."""
    for echo in ["ok", "ok pong x", "err 1 unknown command", "!touch tap"]:
        assert board.ask(echo) == ""


def test_longest_reply_fits(board):
    look = "scene morse color=ffffff color2=ffffff speed=400 level=99 seed=4294967295 phase=999 n=1000 text=" + "W" * 24
    board.ask("set name " + "n" * 24)
    assert board.ask(look) == "ok"
    assert status(board)["reset"] == "power"  # the last field is there
    spec = look.split(" ", 1)[1].replace(" ", ",")
    assert board.ask(f"set scene {spec}").startswith("ok")
    assert board.ask(f"set idle {spec}").startswith("ok")
    assert board.ask("get all").endswith("touch_step=40")


def test_loader_only_on_request(board):
    assert board.ask("dfu") == "ok boot loader"
    assert board.request() == 1
    board.ask("reboot")
    assert board.request() == 2


# ---------------------------------------------------------------- what is shown
def test_without_computer_plays_the_garland():
    b = SimBoard("AA", host=False)
    b.run(20)
    b.run(6000)
    assert status(b)["scene"] == "garland" and status(b)["show"] == "base"
    seen = set()
    for _ in range(200):
        b.run(100)
        seen.add(b.light())
    assert len(seen) > 100  # it moves
    assert all(sum(x) > 0 for x in seen)  # and is never dark


def test_start_show_once_per_image():
    b = SimBoard("AA", host=False)
    lit = []
    for _ in range(6):
        b.run(200)
        lit.append(max(range(6), key=lambda i: b.light()[i]))
        b.run(200)
    assert lit == [0, 1, 2, 3, 4, 5]
    b.run(5000)
    b.reboot()
    b.host(False)
    b.run(500)
    assert status(b)["show"] == "base"
    assert b.light() == (0,) * 6  # dark until it is clear whether a computer is there


def test_state_expires(board):
    assert board.ask("state working ttl=5") == "ok"
    board.run(4900)
    assert status(board)["scene"] == "working"
    board.run(200)
    assert status(board)["show"] == "base"
    board.ask("state working")
    board.run(29000)
    assert board.ask("state working") == "ok"  # refreshed
    board.run(29000)
    assert status(board)["scene"] == "working"
    board.run(1100)
    assert status(board)["show"] == "base"


def test_frames_expire(board):
    board.ask("frame ff0000 00ff00")
    board.run(500)
    assert board.light()[0] > 0
    board.run(600)
    assert status(board)["show"] == "base"


def test_computer_goes_away(board):
    board.ask("scene ocean")
    board.ask("events on")
    board.host(False)
    board.run(1000)
    assert status(board)["scene"] == "ocean"  # a short break, for example a bus reset
    board.run(1200)
    s = status(board)
    assert (s["show"], s["scene"], s["events"]) == ("base", "garland", "0")


def test_suspend_is_dark(board):
    board.ask("rgb all ffffff")
    board.run(1000)
    assert min(board.light()) > 0
    board.host(True, True, True)
    board.run(10)
    assert board.light() == (0,) * 6
    board.host(True, False, True)
    board.run(1000)
    assert min(board.light()) > 0


def test_limit_and_heat(board):
    board.ask("set gain 100,100,100")
    board.ask("rgb all ffffff")
    board.run(2000)
    assert abs(board.light()[0] / LIGHT_MAX - 0.5) < 0.01
    board.ask("set limit 10")
    board.run(1000)
    assert abs(board.light()[0] / LIGHT_MAX - 0.1) < 0.005
    board.sense(temp=75)
    last = board.light()[0]
    for _ in range(90):
        board.run(1000)
        now = board.light()[0]
        assert now <= last and last - now < LIGHT_MAX * 0.1 * 0.02  # slowly
        last = now
    assert status(board)["heat"] == "20"
    board.sense(temp=60)
    board.run(90000)
    assert status(board)["heat"] == "100"


def test_no_step_when_the_scene_changes(board):
    board.ask("rgb all ffffff")
    board.run(1000)
    board.ask("scene embers")
    last = board.picture()
    for _ in range(40):
        board.run(10)
        now = board.picture()
        assert all(abs(a - b) < 65535 * 0.12 for a, b in zip(now, last, strict=True))
        last = now


def test_boards_differ_by_birth():
    boards = [SimBoard(f"{i:024X}", host=False) for i in range(15)]
    pictures = []
    for b in boards:
        b.run(6000)
        track = []
        for _ in range(50):
            b.run(200)
            track.append(b.picture())
        pictures.append(tuple(track))
    assert len(set(pictures)) == 15


def test_same_clock_and_seed_same_picture():
    a, b = SimBoard("AA"), SimBoard("BB")
    a.run(6000)
    b.run(9170)
    for x in (a, b):
        x.ask("time 5000000")
        x.ask("scene garland seed=7")
        x.run(1000)
    for _ in range(100):
        a.run(50)
        b.run(50)
        assert a.picture() == b.picture()


# ---------------------------------------------------------------- the flash limit
def flashes(track, step):
    """The most flashes in any second; track: one value per 10 ms. As in WCAG 2.3.1 a flash is a pair of opposing
    changes of 10 % of the full light or more, so seven changes are three flashes."""
    turns, extreme, up = [], track[0], None
    for i, v in enumerate(track):
        if up is not True and v - extreme >= step:
            turns.append(i)
            up, extreme = True, v
        elif up is not False and extreme - v >= step:
            turns.append(i)
            up, extreme = False, v
        elif (up is True and v > extreme) or (up is False and v < extreme):
            extreme = v
        elif up is None:
            extreme = min(extreme, v) if v < extreme else extreme
    worst = 0
    for k, i in enumerate(turns):
        worst = max(worst, sum(1 for j in turns[k:] if j < i + 100))
    return worst // 2


def record(board, seconds):
    out = []
    for _ in range(int(seconds * 100)):
        board.run(10)
        out.append(board.light())
    return out


def worst_flashes(track):
    step = 2 * LIGHT_MAX // 10
    red = flashes([x[0] + x[3] for x in track], step)
    green = flashes([x[1] + x[4] for x in track], step)
    blue = flashes([x[2] + x[5] for x in track], step)
    return max(red, green, blue)


OTHERS = "ocean sunrise rain embers heartbeat rainbow solid breathe pulse wave chase progress morse"
SCENES = [*FESTIVE, *OTHERS.split()]
STATES = ["idle", "working", "waiting", "done", "error", "busy", "notice"]


def test_the_lists_are_complete(board):
    assert names(board, "scenes festive") == FESTIVE
    assert names(board, "scenes") == SCENES
    assert names(board, "states") == STATES


@pytest.mark.parametrize("name", SCENES + STATES)
def test_no_scene_flashes_too_fast(board, name):
    """At full light and without colour correction, at normal and at the highest speed, with hard colours."""
    for line in ("set limit 100", "set gain 100,100,100", "bright 100"):
        board.ask(line)
    if name == "custom":  # as hard as a pattern can be
        give(board, "white white 0 50; dark dark 0 50; red blue 0 60; blue red 0 60; dark white 50 0")
    word = "state" if name in STATES else "scene"
    tail = " ttl=80000" if word == "state" else ""
    for extra in ("", " speed=400", " speed=400 color=ff0000 color2=ffffff n=5", " speed=400 color=ffffff seed=9 n=1"):
        assert board.ask(f"{word} {name}{extra}{tail}") == "ok"
        seconds = 140 if name == "classic" and not extra else 40
        assert worst_flashes(record(board, seconds)) <= 3, extra


@pytest.mark.parametrize("name", SCENES + STATES)
def test_normal_speed_needs_no_limiter(board, name):
    """The limiter is a safety net. A scene as designed must not touch it."""
    board.ask("set limit 100")
    if name == "custom":
        give(board, pattern.READY["newyear"])
    word = "state" if name in STATES else "scene"
    board.ask(f"{word} {name}" + (" ttl=80000" if word == "state" else ""))
    for _ in range(1400 if name == "classic" else 400):
        board.run(100)
        assert status(board)["limited"] == "0"


def test_a_program_cannot_flash_either(board):
    for line in ("set limit 100", "set gain 100,100,100"):
        board.ask(line)
    for on, off, hold in (
        ("frame ffffff ffffff", "frame 000000 000000", 5),
        ("rgb all ff0000", "rgb all 0000ff", 10),
        ("on", "off", 10),
        ("bright 100", "bright 0", 15),
        ("scene solid color=ffffff", "scene solid color=000000", 12),
    ):
        board.ask("scene solid color=ffffff")
        track = []
        for i in range(300):
            assert board.ask(on if i % 2 else off) == "ok"
            for _ in range(hold):
                board.run(10)
                track.append(board.light())
        assert worst_flashes(track) <= 3, on


# ---------------------------------------------------------------- finger
def test_gestures_without_computer():
    b = SimBoard("AA", host=False)
    b.run(6000)
    for want in [*FESTIVE[1:-1], FESTIVE[0]]:  # "custom" is left out while there is no pattern
        tap(b)
        b.run(600)
        assert status(b)["scene"] == want
    tap(b)
    b.run(120)
    tap(b)
    b.run(1000)
    assert status(b)["on"] == "0" and b.light() == (0,) * 6
    tap(b)
    b.run(1000)
    assert status(b)["on"] == "1" and status(b)["scene"] == FESTIVE[0]  # a tap wakes it, the scene stays
    b.sense(TOUCH_FINGER)
    b.run(2500)
    b.sense(TOUCH_IDLE)
    b.run(200)
    dimmed = int(status(b)["bright"])
    assert dimmed < 70
    b.run(3000)
    b.reboot()
    b.host(False)
    b.run(3000)
    assert int(status(b)["bright"]) == dimmed  # kept


def test_scene_chosen_by_finger_survives_the_power_cut():
    b = SimBoard("AA", host=False)
    b.run(6000)
    tap(b)
    b.run(4000)
    b.reboot()
    b.host(False)
    b.run(3000)
    assert status(b)["scene"] == "classic"


def test_touch_events(board):
    board.ask("events on")
    before = status(board)["scene"]
    tap(board)
    board.run(600)
    assert board.output().split() == b"!touch down !touch up !touch tap".split()
    board.sense(TOUCH_FINGER)
    board.run(1000)
    board.sense(TOUCH_IDLE)
    board.run(600)
    assert board.output().split() == b"!touch down !touch hold !touch release".split()
    assert status(board)["scene"] == before  # the program decides, not the board
    board.host(True, False, False)  # the program is gone
    tap(board)
    board.run(600)
    assert status(board)["scene"] == "garland"


@pytest.mark.parametrize("drop", [60, 120, 310])
def test_touch_through_a_cap_with_noise_and_drift(drop):
    rng = random.Random(drop)
    b = SimBoard("AA", host=False)
    b.run(6000)

    def hold(ms, base, down=0):
        for _ in range(ms // 10):
            b.sense(base - down + rng.randint(-9, 9))
            b.run(10)

    base = 790
    for _ in range(300):  # five minutes, the room gets warmer
        base -= 0.2
        hold(1000, round(base))
    assert status(b)["scene"] == "garland"  # no ghost
    hold(150, round(base), drop)
    hold(800, round(base))
    assert status(b)["scene"] == "classic"


def test_finger_at_power_on_is_no_gesture():
    b = SimBoard("AA", host=False)
    b.sense(TOUCH_FINGER)
    b.run(6000)
    b.sense(TOUCH_IDLE)
    b.run(3000)
    assert status(b)["scene"] == "garland"
    tap(b)
    b.run(1000)
    assert status(b)["scene"] == "classic"


# ---------------------------------------------------------------- settings
def test_power_cut_at_every_step():
    b = SimBoard("AA")
    b.run(6000)
    b.ask("set name old")
    assert b.ask("save").startswith("ok")
    for writes in range(20):  # over both pages and the change between them
        old = "old" if writes == 0 else f"n{writes - 1}"
        new = f"n{writes}"
        for cut in range(0, 40):
            b.power_cut(cut)
            b.ask(f"set name {new}")
            done = b.ask("save").startswith("ok")
            b.reboot()
            got = fields(b.ask("get name"))["name"]
            assert got == (new if done else got) and got in (old, new), (writes, cut)
            if got == new:
                break
            b.ask(f"set name {old}")
        else:
            pytest.fail("never written")


def test_flash_is_written_late_and_once(board):
    board.power_cut(1000)
    for i in range(100):
        board.ask(f"set limit {i + 1}")
        board.run(500)
    import ctypes

    mem = ctypes.string_at(board.so.sim_flash(board._p), 8192)
    slots = sum(mem[i : i + 256] != b"\xff" * 256 for i in range(0, 8192, 256))
    assert slots == 1  # only the start show has been noted
    board.run(2500)
    mem = ctypes.string_at(board.so.sim_flash(board._p), 8192)
    assert sum(mem[i : i + 256] != b"\xff" * 256 for i in range(0, 8192, 256)) == 2


def test_random_flash_content_gives_defaults():
    rng = random.Random(3)
    b = SimBoard("AA")
    for _ in range(50):
        mem = b.so.sim_flash(b._p)
        for i in range(8192):
            mem[i] = rng.randrange(256)
        b.reboot()
        assert fields(b.ask("get all"))["scene"] == "garland"
        b.ask("set name x1")
        assert b.ask("save").startswith("ok")
        b.reboot()
        assert fields(b.ask("get name"))["name"] == "x1"


def test_save_takes_the_present_look(board):
    board.ask("scene snow speed=50 color=ffffff")
    assert board.ask("save") == "ok scene=snow,color=ffffff,speed=50"
    board.ask("rgb tip 112233")
    assert board.ask("save") == "ok scene=solid,color=112233,color2=000000"
    board.ask("state working")
    assert "working" not in board.ask("save")  # a lamp must not say "working" for ever


def test_weeks_of_uptime(board):
    board.ask("scene garland")
    for days in range(60):
        board.so.sim_skip(board._p, 86400000)
        board.run(50)
        assert status(board)["show"] == "scene", days
    assert board.ask("state done ttl=5") == "ok"
    board.run(5100)
    assert status(board)["show"] == "base"


# ---------------------------------------------------------------- the way back
def test_boot_decision(board):
    boot = board.so.sim_boot
    assert boot(1) == 0
    assert [boot(0) for _ in range(3)] == [0, 0, 1]  # three starts that did not survive, then the ROM loader
    assert boot(0) == 0  # and a clean count after it
    boot(1)
    for _ in range(10):
        assert boot(0) == 0
        board.so.sim_boot_survived()
    board.so.sim_boot_garbage(0x12345678, 77, 99)  # RAM after a power cycle
    assert boot(0) == 0
    board.so.sim_boot_garbage(0xB007DF11, 0, 0)  # the command
    assert boot(0) == 1
    assert boot(0) == 0


# ---------------------------------------------------------------- patterns
RED_GREEN = "red dark 0 500; dark green 200 300"


def alone(b, ms=3000):
    b.host(False, False, False)
    b.run(ms)


def test_a_pattern_plays_as_written(board):
    give(board, RED_GREEN)
    assert fields(board.ask("pattern get"))["n"] == "2" and board.ask("pattern get 1") == "ok ff1408 000000 0 500"
    board.run(400)  # past the cross-fade
    seen = set()
    for _ in range(200):
        board.run(10)
        st = status(board)
        seen.add((st["tip"] != "000000", st["side"] != "000000"))
    assert {(True, False), (False, True)} <= seen
    board.ask("scene custom speed=200")
    assert status(board)["scene"] == "custom,speed=200"


def test_a_saved_pattern_plays_from_a_power_bank():
    b = SimBoard("AA")
    b.run(6000)
    give(b, RED_GREEN)
    assert b.ask("save") == "ok scene=custom"
    b.reboot()
    alone(b)
    assert status(b)["scene"] == "custom" and fields(b.ask("pattern get")) == {"n": "2", "max": "20", "saved": "1"}
    picture = {status(b)["tip"] for _ in range(40) if b.run(50) is None}
    assert {"ff1408", "000000"} <= picture
    tap(b)
    b.run(700)
    assert status(b)["scene"] == "garland"
    for _ in range(8):  # the finger comes back to it
        tap(b)
        b.run(700)
    assert status(b)["scene"] == "custom"
    assert b.ask("factory") == "ok"
    b.reboot()
    alone(b)
    assert status(b)["scene"] == "garland" and fields(b.ask("pattern get"))["n"] == "0"


def test_a_pattern_that_was_only_tried_is_gone_after_the_plug(board):
    give(board, RED_GREEN)
    board.ask("save")
    give(board, "blue blue 0 100")
    assert fields(board.ask("pattern get"))["saved"] == "0"
    board.reboot()
    assert board.ask("pattern get 1") == "ok ff1408 000000 0 500"


@pytest.mark.parametrize("line", ["pattern add 1 2 3 4", "pattern add ffffff ffffff 0 49", "pattern add ffffff ffffff 60001 0",
                                  "pattern add ffffff ffffff 0", "pattern get 1", "pattern run", "pattern x", "scene custom",
                                  "set scene custom", "pattern get 0", "pattern new 1"])  # fmt: skip
def test_bad_patterns(board, line):
    assert board.ask("pattern new") == "ok n=0 max=20"
    assert board.ask(line).startswith("err ")


def test_twenty_steps(board):
    board.ask("pattern new")
    for i in range(20):
        assert board.ask("pattern add 010203 040506 60000 60000") == f"ok n={i + 1} max=20"
    assert board.ask("pattern add 010203 040506 0 100").startswith("err 4")
    assert board.ask("pattern run").startswith("ok") and board.ask("scene custom phase=999 speed=400") == "ok"
    board.run(1000)
    assert board.ask("save").startswith("ok")
    board.reboot()
    assert board.ask("pattern get 20") == "ok 010203 040506 60000 60000"


def test_power_cut_while_a_pattern_is_saved():
    b = SimBoard("AA")
    b.run(6000)
    assert b.ask("set name kept") == "ok" and b.ask("save").startswith("ok")
    old = 100
    give(b, f"red red 0 {old}")
    b.ask("save")
    for new in range(101, 121):  # over both pages
        for cut in range(0, 80):
            b.power_cut(cut)
            give(b, f"red red 0 {new}")
            done = b.ask("save").startswith("ok")
            b.reboot()
            got = int(b.ask("pattern get 1").split()[-1])
            assert got in (old, new) and (got == new or not done), (new, cut)
            assert fields(b.ask("get all"))["name"] == "kept" and fields(b.ask("get all"))["scene"] == "custom"
            if done:
                break
        else:
            pytest.fail("never written")
        old = new
