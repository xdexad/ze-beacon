"""The terminal app: all lamps as live cells, scenes with their parameters, rules and events. Keyboard first, 80 x 24 is enough."""

from __future__ import annotations

import threading
import time
from typing import Any, ClassVar

from rich.text import Text
from textual import on, work
from textual.app import App as TextualApp
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Grid, Horizontal, Vertical
from textual.message import Message
from textual.screen import ModalScreen
from textual.widgets import Footer, Input, Label, OptionList, RichLog, Static, TabbedContent, TabPane

from . import ipc, proto
from .errors import BeaconError
from .rules import EXAMPLE, Rules
from .service import raise_error

EMPTY = """[b]No lamp yet.[/b]

Plug in a Beacon: it appears here within a second.

No Beacon at hand? Press [b]v[/b] for five virtual ones. They run the real effects of the firmware.

Plugged in and still nothing? Run [b]beacon doctor[/b] in another terminal."""
CELL = 15
FIELDS = ("color", "color2", "speed", "level")
HINTS = {"color": "gold, #f80", "color2": "", "speed": "100", "level": "100"}


class Link:
    """The daemon, or one of our own when none runs. Then hooks and rules work as long as this window is open."""

    def __init__(self) -> None:
        self._own: Any = None
        self._server: Any = None
        self._local = threading.local()
        if (c := ipc.connect()) is None:
            from .daemon import Daemon

            self._own = Daemon().start()
            self._server = ipc.Server(self._own.handle)
        else:
            c.close()

    @property
    def own(self) -> bool:
        return self._own is not None

    def call(self, op: str, **request: Any) -> dict[str, Any]:
        message = {"op": op, **request}
        if self._own:
            reply = self._own.handle(message)
        else:
            client = getattr(self._local, "client", None) or ipc.connect()
            if client is None:
                raise BeaconError("the daemon has gone")
            self._local.client = client
            try:
                reply = client.call(message)
            except BeaconError:
                self._local.client = None
                raise
        if not reply.get("ok"):
            raise_error(reply)
        return reply

    def close(self) -> None:
        if self._server:
            self._server.close()
            self._own.close()


def screen_color(rrggbb: str) -> str:
    """The light of an LED is linear, a screen is not."""
    parts = [int(rrggbb[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    return "#" + "".join(f"{round(255 * p ** (1 / 2.2)):02x}" for p in parts)


def shown(board: dict[str, Any]) -> str:
    st = board.get("status")
    if not st:
        return "error"
    if st["on"] == "0":
        return "off"
    name = st["scene"].partition(",")[0]
    return name if st["show"] in ("base", "scene", "state") else st["show"]


class Lamp(Static):
    """One board. The upper half of the bar is the tip, the lower half the side."""

    class Picked(Message):
        def __init__(self, serial: str) -> None:
            super().__init__()
            self.serial = serial

    def __init__(self, serial: str) -> None:
        super().__init__()
        self.serial = serial
        self.last: object = None

    def show(self, b: dict[str, Any], current: bool, marked: bool) -> None:
        st = b.get("status") or {}
        dark = st.get("on") == "0" or not st
        tip, side = ("#000000",) * 2 if dark else (screen_color(st["tip"]), screen_color(st["side"]))
        volts = f"{int(st['vbus_mv']) / 1000:.2f} V {st['temp_c']} C" if st else b.get("error", "")[:CELL]
        name = b["name"] if len(b["name"]) < CELL else b["name"][: CELL - 2] + "…"
        now = (tip, side, volts, name, shown(b), current, marked)
        if now == self.last:
            return
        self.last = now
        text = Text(no_wrap=True)
        text.append("▀" * CELL + "\n", style=f"{tip} on {side}")
        text.append(
            f"{'●' if marked else ' '}{name}"[:CELL].ljust(CELL) + "\n", style="bold reverse" if current else "bold"
        )
        text.append(f" {shown(b)}\n")
        text.append(f" {volts}", style="dim")
        self.update(text)

    def on_click(self) -> None:
        self.post_message(self.Picked(self.serial))


class Ask(ModalScreen[str]):
    BINDINGS: ClassVar = [("escape", "dismiss('')", "Cancel")]

    def __init__(self, question: str, value: str) -> None:
        super().__init__()
        self.question, self.value = question, value

    def compose(self) -> ComposeResult:
        with Vertical(id="ask"):
            yield Label(self.question)
            yield Input(self.value)

    @on(Input.Submitted)
    def answer(self, event: Input.Submitted) -> None:
        self.dismiss(event.value.strip())


class App(TextualApp[int]):
    TITLE = "ZE Beacon"
    ENABLE_COMMAND_PALETTE = False
    CSS = """
    #top { height: 1; background: $panel; padding: 0 1; }
    #lamps { grid-size: 5; grid-gutter: 0 1; height: auto; max-height: 12; overflow-y: auto; grid-rows: 4; }
    #empty { height: auto; padding: 1 3; display: none; }
    Lamp { height: 4; width: 15; }
    TabbedContent { height: 1fr; display: none; }
    TabPane { padding: 0; }
    #scenes { width: 26; height: 1fr; border: none; padding: 0 1; }
    #side { padding: 0 1; height: 1fr; overflow-y: auto; }
    .row { height: 1; }
    .row Label { width: 9; }
    .row Input { width: 18; height: 1; border: none; padding: 0; background: $boost; }
    #about { color: $text-muted; height: auto; margin-top: 1; }
    #rules, #events { height: 1fr; padding: 0 1; }
    #ask { width: 50; height: auto; padding: 1 2; background: $panel; border: round $accent; }
    Ask { align: center middle; }
    """
    BINDINGS: ClassVar = [
        Binding("s", "save", "Save"),
        Binding("space", "mark", "Mark", show=False),
        Binding("a", "mark_all", "All"),
        Binding("o", "power", "On/off"),
        Binding("minus", "bright(-10)", "-", show=False),
        Binding("plus,equals_sign", "bright(10)", "Bright", key_display="+/-"),
        Binding("i", "identify", "Number"),
        Binding("n", "name", "Name"),
        Binding("c", "clear", "Clear"),
        Binding("d", "dnd", "Quiet"),
        Binding("v", "virtual", "Virtual", show=False),
        Binding("left_square_bracket", "move(-1)", "[", show=False),
        Binding("right_square_bracket", "move(1)", "Lamp", key_display="[/]"),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(self, link: Link | None = None) -> None:
        super().__init__()
        self.link = link or Link()
        self.boards: list[dict[str, Any]] = []
        self.current = ""
        self.marked: set[str] = set()
        self.lamps: dict[str, Lamp] = {}
        self._order: list[str] = []
        self.festive: list[str] = []
        self.names: list[str] = []
        self.rack: Any = None
        self._seen = 0
        self._quiet = ""
        self._error = ""
        self._wish: tuple[str, str] | None = None
        self._ending = threading.Event()

    @classmethod
    def start(cls) -> int:
        app = cls()
        try:
            app.run()
        finally:
            app._ending.set()
            app.link.close()
            if app.rack:
                app.rack.close()
        return app.return_code or 0

    # -- the screen ---------------------------------------------------------------------------------------------------
    def compose(self) -> ComposeResult:
        yield Static(id="top")
        yield Grid(id="lamps")
        yield Static(EMPTY, id="empty")
        with TabbedContent(id="tabs"):
            with TabPane("Scenes", id="tab-scenes"), Horizontal():
                yield OptionList(id="scenes")
                with Vertical(id="side"):
                    for key in FIELDS:
                        with Horizontal(classes="row"):
                            yield Label(key)
                            yield Input(placeholder=HINTS[key], id=f"p-{key}")
                    yield Static(id="about")
            with TabPane("Rules", id="tab-rules"):
                yield Static(id="rules")
            with TabPane("Events", id="tab-events"):
                yield RichLog(id="events", markup=False, max_lines=500)
        yield Footer(compact=True, show_command_palette=False)

    def on_mount(self) -> None:
        self.look()

    @work(thread=True, exclusive=True, group="look")
    def look(self) -> None:
        """Ask for the picture of all lamps, some times a second."""
        turn = 0
        while not self._ending.is_set() and self.is_running:
            start = time.monotonic()
            try:
                boards = self.link.call("list")["boards"]
                error = ""
                if boards and not self.names:
                    ask = {"on": boards[0]["serial"], "op": "send"}
                    self.names = self.link.call(**ask, line="scenes")["results"][0]["text"].split()
                    self.festive = self.link.call(**ask, line="scenes festive")["results"][0]["text"].split()
                    self.call_from_thread(self._fill_scenes)
                events = self.link.call("seen", after=self._seen)["events"]
                touches: dict[str, Any] = {}
                if turn % 10 == 0:
                    touches = {**self.link.call("dnd"), **self.link.call("adapters")}
            except (BeaconError, IndexError) as e:
                boards, error, events, touches = [], str(e), [], {}
            if self._ending.is_set():
                return
            try:
                self.call_from_thread(self._paint, boards, error, events, touches)
            except RuntimeError:
                return  # the app has ended meanwhile
            turn += 1
            self._ending.wait(max(0.02, (0.1 if boards else 0.4) - (time.monotonic() - start)))

    def _fill_scenes(self) -> None:
        scenes = self.query_one("#scenes", OptionList)
        scenes.clear_options()
        scenes.add_options(self.festive + [n for n in self.names if n not in self.festive])

    def _paint(self, boards: list[dict[str, Any]], error: str, events: list[Any], info: dict[str, Any]) -> None:
        self.boards, self._error = boards, error
        serials = [b["serial"] for b in boards]
        if self.current not in serials:
            self.current = serials[0] if serials else ""
        self.marked &= set(serials)
        grid = self.query_one("#lamps", Grid)
        for s in [s for s in self.lamps if s not in serials]:
            self.lamps.pop(s).remove()
        if new := [s for s in serials if s not in self.lamps]:
            self.lamps.update({s: Lamp(s) for s in new})
            grid.mount_all([self.lamps[s] for s in new])
        if self._order != serials:
            self._order = serials
            grid.sort_children(key=lambda x: serials.index(x.serial) if x.serial in serials else 99)
        for b in boards:
            self.lamps[b["serial"]].show(b, b["serial"] == self.current, b["serial"] in self.marked)
        self.query_one("#empty").display = not boards
        tabs = self.query_one("#tabs")
        if boards and not tabs.display:
            self.call_after_refresh(self.query_one("#scenes").focus)  # what is hidden takes no focus
        tabs.display = bool(boards)
        if info:
            self._quiet = "do not disturb" if info["dnd_until"] else "quiet hours" if info["quiet"] else ""
            self._error = self._error or info.get("error", "")
            self._paint_rules(info)
        self._paint_top()
        for e in events:
            self._seen = e["id"]
            words = " ".join(f"{k}={v}" for k, v in e["event"].items())
            took = f"rule {e['rule']}" + (", quiet" if e["quiet"] else "") if e["rule"] else "no rule"
            self.query_one("#events", RichLog).write(
                f"{time.strftime('%H:%M:%S', time.localtime(e['at']))} {words} ({took})"
            )
        self._paint_about()

    def _paint_top(self) -> None:
        text = Text(no_wrap=True, overflow="ellipsis")
        text.append("ZE Beacon", style="bold")
        text.append(f"  {len(self.boards)} lamp{'s' if len(self.boards) != 1 else ''}")
        text.append(f"  {len(self.marked)} marked" if self.marked else "")
        text.append("  no daemon: works while this window is open" if self.link.own else "")
        text.append(f"  {self._quiet}" if self._quiet else "", style="bold")
        text.append(f"  {self._error}" if self._error else "", style="bold red")
        self.query_one("#top", Static).update(text)

    def _paint_about(self) -> None:
        b = next((b for b in self.boards if b["serial"] == self.current), None)
        if not b or not (st := b.get("status")):
            return
        lines = [f"{b['name']}  {b['serial']}", st["scene"]]
        if b.get("source"):
            lines.append(f"from {b['source']}")
        if b.get("drawn_by"):
            lines.append(f"drawn by {b['drawn_by']}")
        lines.append(f"brightness {st['bright']} %, limit {st['limit']} %, firmware {b['fw']}")
        self.query_one("#about", Static).update(Text("\n".join(lines)))

    def _paint_rules(self, info: dict[str, Any]) -> None:
        from . import config, paths
        from .cli_more import _rule_text

        lines = [str(paths.config_file())]
        try:
            rules = Rules(config.load())
            for r in rules.rules:
                when = ", ".join(f"{k}={'|'.join(v)}" for k, v in r.when.items())
                lines.append(f"{r.number}. {when} -> {_rule_text(r)}")
            if q := rules.quiet:
                lines.append(f"Quiet from {q.begin:%H:%M} to {q.end:%H:%M} at {q.level} %")
            if not rules.rules:
                lines += [
                    "No rules yet. Print a file to begin with: beacon rules --example",
                    *EXAMPLE.splitlines()[12:15],
                ]
        except BeaconError as e:
            lines.append(f"Mistake: {e}")
        lines += [f"{k}: {v}" for k, v in info.get("adapters", {}).items()]
        self.query_one("#rules", Static).update(Text("\n".join(lines)))

    # -- what the keys do ---------------------------------------------------------------------------------------------
    @property
    def who(self) -> str:
        """The marked lamps, or the one under the cursor."""
        return ",".join(self.marked) or self.current

    def do(self, done: str, op: str, **request: Any) -> None:
        if self.who:
            self._do(done, op, {"on": self.who, **request})

    @work(thread=True, group="do")
    def _do(self, done: str, op: str, request: dict[str, Any]) -> None:
        try:
            reply = self.link.call(op, **request)
            bad = next((r for r in reply.get("results", []) if not r["ok"]), None)
            if bad:
                self.notify(f"{bad['name']}: {bad['text']}", severity="error")
            elif done:
                self.notify(done, timeout=2)
        except BeaconError as e:
            self.notify(str(e), severity="error")

    def on_key(self, event: Any) -> None:
        """Arrows to the left and right walk over the lamps, unless a text field uses them."""
        if event.key in ("left", "right") and not isinstance(self.focused, Input):
            self.action_move(1 if event.key == "right" else -1)
            event.prevent_default()

    def action_move(self, step: int) -> None:
        serials = [b["serial"] for b in self.boards]
        if serials:
            self.current = serials[(serials.index(self.current) + step) % len(serials)]
            self.lamps[self.current].scroll_visible()

    @on(Lamp.Picked)
    def picked(self, event: Lamp.Picked) -> None:
        self.current = event.serial

    def action_mark(self) -> None:
        self.marked ^= {self.current} if self.current else set()

    def action_mark_all(self) -> None:
        everyone = {b["serial"] for b in self.boards}
        self.marked = set() if self.marked == everyone else everyone

    @on(OptionList.OptionHighlighted, "#scenes")
    def moved(self, event: OptionList.OptionHighlighted) -> None:
        self.play()

    @on(OptionList.OptionSelected, "#scenes")
    def chosen(self, event: OptionList.OptionSelected) -> None:
        self.play()

    @on(Input.Submitted, ".row Input")
    @on(Input.Blurred, ".row Input")
    def parameter(self, event: Any) -> None:
        if event.value or self._wish:
            self.play()

    def play(self) -> None:
        scenes = self.query_one("#scenes", OptionList)
        if scenes.highlighted is None:
            return
        name = str(scenes.get_option_at_index(scenes.highlighted).prompt)
        try:
            line = f"scene {name}" + proto.params({k: self.query_one(f"#p-{k}", Input).value or None for k in FIELDS})
        except BeaconError as e:
            self.notify(str(e), severity="warning")
            return
        if (wish := (self.who, line)) != self._wish:
            self._wish = wish
            self.do("", "show", line=line)

    def action_save(self) -> None:
        self.do("Saved: this is now the look without a computer", "save")

    def action_clear(self) -> None:
        self._wish = None
        self.do("Back to the saved look", "show", line="clear")

    def action_identify(self) -> None:
        self.do("", "identify")

    def action_power(self) -> None:
        b = next((b for b in self.boards if b["serial"] == self.current), None)
        if b and b.get("status"):
            self.do("", "show", line="on" if b["status"]["on"] == "0" else "off")

    def action_bright(self, step: int) -> None:
        b = next((b for b in self.boards if b["serial"] == self.current), None)
        if b and b.get("status"):
            self.do("", "send", line=f"bright {min(max(int(b['status']['bright']) + step, 0), 100)}")

    def action_dnd(self) -> None:
        self._do("", "dnd", {"seconds": 0 if self._quiet == "do not disturb" else 3600})
        self.notify(
            "Do not disturb: off" if self._quiet == "do not disturb" else "Do not disturb for one hour", timeout=2
        )

    def action_name(self) -> None:
        b = next((b for b in self.boards if b["serial"] == self.current), None)
        if b is None:
            return

        def named(name: str | None) -> None:
            if name:
                self._do(f"This is {name} now", "name", {"on": b["serial"], "name": name})

        self.push_screen(Ask("Name of this lamp (A-Z a-z 0-9 - _ .)", b["name"]), named)

    @work(thread=True)
    def action_virtual(self) -> None:
        if self.rack or self.boards:
            return
        from .sim import Rack

        try:
            self.rack = Rack(5)
            self.rack.start()
        except (BeaconError, OSError) as e:
            self.notify(str(e), severity="error")
