"""The terminal app at 80 x 24 with simulated boards."""

from __future__ import annotations

import asyncio

import pytest
from test_daemon import shows, until

from ze_beacon import ipc
from ze_beacon.sim import Rack

pytest.importorskip("textual")

from ze_beacon.ui import App


def drive(steps):
    async def main():
        app = App()
        try:
            async with app.run_test(size=(80, 24)) as pilot:
                await steps(app, pilot)
        finally:
            app._ending.set()
            app.link.close()
            if app.rack:
                app.rack.close()

    asyncio.run(main())


async def wait(pilot, what, seconds=8.0):
    for _ in range(int(seconds / 0.05)):
        if what():
            return
        await pilot.pause(0.05)
    raise AssertionError("did not happen")


def text(app):
    return "\n".join("".join(s.text for s in line) for line in app.screen._compositor.render_strips())


def test_scenes_marks_and_saving(own_world):
    async def steps(app, pilot):
        await wait(pilot, lambda: len(app.boards) == 3 and app.names and app.focused)
        await wait(pilot, lambda: "sim-3" in text(app) and "5.00 V" in text(app))
        assert {shows(rack, i)["scene"] for i in (1, 2, 3)} == {"idle"}  # looking changes nothing
        await pilot.press("right", "down")
        await wait(pilot, lambda: shows(rack, 2)["scene"].startswith("garland"))
        assert shows(rack, 1)["scene"] == "idle"
        await pilot.press("a", "down")
        await wait(pilot, lambda: all(shows(rack, i)["scene"].startswith("classic") for i in (1, 2, 3)))
        await pilot.press("o")
        await wait(pilot, lambda: shows(rack, 2)["on"] == "0")
        await wait(pilot, lambda: app.boards[1]["status"]["on"] == "0")
        await pilot.press("o", "s")
        await wait(pilot, lambda: shows(rack, 3)["on"] == "1")
        app.query_one("#p-color").focus()
        await pilot.press("g", "o", "l", "d", "enter")
        await wait(pilot, lambda: "color=ffb020" in shows(rack, 1)["scene"])

    with Rack(3) as rack:
        drive(steps)


def test_an_empty_start_explains_itself(own_world):
    async def steps(app, pilot):
        await pilot.pause(0.6)
        assert "Plug in a Beacon" in text(app) and app.link.own
        await pilot.press("v")
        await wait(pilot, lambda: len(app.boards) == 5)
        assert "sim-5" in text(app)

    drive(steps)
    assert ipc.connect() is None  # the daemon of the window ends with it


def test_a_name_for_a_lamp(own_world):
    async def steps(app, pilot):
        await wait(pilot, lambda: app.boards and app.focused)
        await pilot.press("n")
        await pilot.pause(0.1)
        app.screen.query_one("Input").value = "tree-1"
        await pilot.press("enter")
        await wait(pilot, lambda: app.boards[0]["name"] == "tree-1")

    with Rack(1):
        drive(steps)


def test_lamps_come_and_go(own_world):
    async def steps(app, pilot):
        await wait(pilot, lambda: len(app.boards) == 2)
        rack.unplug(next(iter(rack.boards)))
        await wait(pilot, lambda: len(app.boards) == 1)
        until(lambda: "sim-1" not in text(app), why="gone from the screen")

    with Rack(2) as rack:
        drive(steps)
