"""Patterns of the user, from the command line to the lamp on a power bank."""

from __future__ import annotations

import json
import subprocess

import pytest
from test_play import BEACON, served  # noqa: F401

from ze_beacon import pattern
from ze_beacon.errors import UsageError
from ze_beacon.sim import Rack


def beacon(*args):
    return subprocess.run([*BEACON, *args], capture_output=True, text=True, timeout=30)


def test_text():
    steps = pattern.parse("# remark\n#ff8800 dark 300 700 # soft\n\nred OFF 0 50; f80 green 1 60000")
    assert [s.line for s in steps] == ["ff8800 000000 300 700", "ff1408 000000 0 50", "ff8800 10d030 1 60000"]
    assert pattern.parse(pattern.text([s.line for s in steps])) == steps


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "red green 300",
        "red green 0 49",
        "red green 0 60001",
        "nocolour red 1 99",
        "red red 0 -5",
        "red red 0 99;" * 21,
    ],
)
def test_bad_text(bad):
    with pytest.raises(UsageError):
        pattern.parse(bad)


def test_ready_ones():
    assert all(pattern.find(name) for name in pattern.READY)
    with pytest.raises(UsageError, match="newyear"):
        pattern.find("nothing-like-this")


def check(rack, tmp_path):
    path = tmp_path / "my.txt"
    path.write_text("red green 300 700\ngreen red 300 700\n")
    p = beacon("pattern", str(path), "--save")
    assert p.returncode == 0, p.stderr
    rows = json.loads(beacon("pattern", "--json").stdout)
    assert len(rows) == 3 and all(r["steps"] == ["ff1408 10d030 300 700", "10d030 ff1408 300 700"] for r in rows)
    assert "red       green       300   700" in beacon("pattern").stdout
    assert {b.ask("get scene") for b in rack.boards.values()} == {"ok scene=custom"}
    assert beacon("pattern", "--save").returncode != 0 and beacon("pattern", "red green").returncode != 0
    assert beacon("pattern", "--clear").returncode == 0
    assert {b.ask("pattern get") for b in rack.boards.values()} == {"ok n=0 max=20 saved=1"}


def test_with_a_daemon(served, tmp_path):  # noqa: F811
    check(served[0], tmp_path)


def test_without_a_daemon(own_world, tmp_path):
    with Rack(3) as rack:
        check(rack, tmp_path)
