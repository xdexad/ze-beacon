"""The command "beacon"."""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

from . import __version__, proto
from .errors import BeaconError, CommandError, UsageError

SCENE_KEYS = ("color", "color2", "speed", "level", "seed", "phase", "n", "text")


def out(text: str = "") -> None:
    print(text, flush=True)


class Session:
    """The daemon if one runs, otherwise the boards themselves."""

    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self._service: Any = None
        self._client: Any = None

    def __enter__(self) -> Session:
        from . import ipc

        self._client = ipc.connect()
        if self._client is None:
            from .service import Service

            self._service = Service()
            self._service.fleet.refresh()
        return self

    @property
    def daemon(self) -> bool:
        return self._client is not None

    def call(self, op: str, **request: Any) -> dict[str, Any]:
        from .service import raise_error

        message = {"op": op, **request}
        reply = self._client.call(message) if self._client else self._service.handle(message)
        if not reply.get("ok"):
            raise_error(reply)
        return reply

    def __exit__(self, *_: object) -> None:
        if self._service:
            self._service.close()
        if self._client:
            self._client.close()


def report(args: argparse.Namespace, reply: dict[str, Any], done: str = "") -> int:
    rows = reply.get("results", [])
    bad = [r for r in rows if not r["ok"]]
    if args.json:
        out(json.dumps(reply))
    else:
        for r in rows:
            if not r["ok"]:
                print(f"{r['name']}: {r['text']}", file=sys.stderr)
            elif not done:
                out(f"{r['name']}: {r['text'] or 'ok'}")
        if done and not args.quiet:
            good = len(rows) - len(bad)
            out(f"{done}: {good} Beacon{'s' if good != 1 else ''}")
    return 1 if bad else 0


def dry(args: argparse.Namespace, text: str) -> bool:
    if getattr(args, "dry_run", False):
        out(f"would do: {text}")
        return True
    return False


# ---------------------------------------------------------------- looking
def cmd_list(args: argparse.Namespace) -> int:
    with Session(args) as s:
        reply = s.call("list", on=args.on)
    boards = reply["boards"]
    if args.json:
        out(json.dumps(reply, indent=2))
        return 0
    if not boards and not reply["errors"]:
        out("No Beacon found. Plug one in, or try the simulator: beacon sim --count 15")
        return 3
    if boards:
        out(f"{'#':>2}  {'NAME':<18} {'SERIAL':<24}  {'SHOWS':<22} {'USB V':>5} {'TEMP':>5}  FIRMWARE")
    for b in boards:
        st = b.get("status")
        if not st:
            out(f"{b['index']:>2}  {b['name']:<18} {b['serial']:<24}  {b['error']}")
            continue
        shows = "off" if st["on"] == "0" else st["scene"] if st["show"] in ("base", "scene", "state") else st["show"]
        shows = shows if len(shows) <= 22 else shows[:21] + "…"
        sim = " (simulated)" if b["simulated"] else ""
        out(
            f"{b['index']:>2}  {b['name']:<18} {b['serial']:<24}  {shows:<22} {int(st['vbus_mv']) / 1000:>5.2f} "
            f"{st['temp_c']:>3} C  {b['fw']} {b['build']}{sim}"
        )
    for path, why in reply["errors"].items():
        print(f"{path}: {why}", file=sys.stderr)
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    with Session(args) as s:
        reply = s.call("list", on=args.on)
    if args.json:
        out(json.dumps(reply, indent=2))
        return 0
    for b in reply["boards"]:
        out(f"{b['name']}  {b['serial']}  {b['port']}")
        for key, value in (b.get("status") or {"error": b.get("error", "")}).items():
            out(f"  {key:<11} {value}")
    return 0


def cmd_scenes(args: argparse.Namespace) -> int:
    with Session(args) as s:
        scenes = s.call("send", on=args.on, line="scenes")["results"][0]["text"].split()
        festive = s.call("send", on=args.on, line="scenes festive")["results"][0]["text"].split()
        states = s.call("send", on=args.on, line="states")["results"][0]["text"].split()
    if args.json:
        out(json.dumps({"scenes": scenes, "festive": festive, "states": states}))
        return 0
    out("Festive:  " + " ".join(festive))
    out("Others:   " + " ".join(x for x in scenes if x not in festive))
    out("States:   " + " ".join(states))
    out("Parameters: --color --color2 --speed 10..400 --level 0..100 --seed --phase 0..999 --n --text")
    return 0


# ---------------------------------------------------------------- showing
def cmd_set(args: argparse.Namespace) -> int:
    line = f"rgb {args.led} {proto.color(args.color)} {args.fade}" + (f" ttl={args.ttl}" if args.ttl else "")
    on = args.on or args.target
    if dry(args, f"{line} on {on}"):
        return 0
    with Session(args) as s:
        return report(args, s.call("show", on=on, line=line), "set")


def scene_line(name: str, args: argparse.Namespace) -> str:
    return f"scene {name}" + proto.params({k: getattr(args, k, None) for k in SCENE_KEYS})


def cmd_scene(args: argparse.Namespace) -> int:
    line = scene_line(args.name, args)
    if dry(args, f"{line} on {args.on or 'all'}"):
        return 0
    with Session(args) as s:
        return report(args, s.call("show", on=args.on, line=line), args.name)


def cmd_state(args: argparse.Namespace) -> int:
    with Session(args) as s:
        reply = s.call("state", on=args.on, state=args.name, ttl=args.ttl, n=args.n, source=args.source)
        if not s.daemon and not args.json and not args.quiet:
            print(f"no daemon: this state ends after {args.ttl} s", file=sys.stderr)
        return report(args, reply, args.name)


def simple(line: str, done: str) -> Any:
    def run(args: argparse.Namespace) -> int:
        with Session(args) as s:
            return report(
                args, s.call("show" if line in ("clear", "on", "off") else "send", on=args.on, line=line), done
            )

    return run


def cmd_bright(args: argparse.Namespace) -> int:
    if not 0 <= args.percent <= 100:
        raise UsageError("brightness is 0 to 100")
    with Session(args) as s:
        return report(args, s.call("send", on=args.on, line=f"bright {args.percent}"), f"brightness {args.percent} %")


def cmd_save(args: argparse.Namespace) -> int:
    if dry(args, f"save the present look on {args.on or 'all'}"):
        return 0
    with Session(args) as s:
        return report(args, s.call("save", on=args.on))


def cmd_pattern(args: argparse.Namespace) -> int:
    """beacon pattern [WHAT] [--save]: blinking of your own, kept and played by the board itself."""
    from . import pattern

    def send(line: str) -> list[dict[str, Any]]:
        try:
            reply = s.call("send", on=args.on, line=line)
        except CommandError as e:
            if e.code == 1:
                raise BeaconError(
                    "these boards have an older firmware without patterns. Run: beacon flash --all"
                ) from None
            raise
        for r in reply["results"]:
            if not r["ok"]:
                raise BeaconError(f"{r['name']}: {r['text']}")
        return list(reply["results"])

    if args.clear and (args.what or args.save):
        raise UsageError("--clear stands alone")
    steps = pattern.find(args.what) if args.what else []
    if steps and dry(args, f"{len(steps)} steps{', and save them' if args.save else ''} on {args.on or 'all'}"):
        return 0
    if args.clear and dry(args, f"forget the pattern on {args.on or 'all'}"):
        return 0
    with Session(args) as s:
        if args.clear:
            send("pattern clear")
            return report(args, s.call("show", on=args.on, line="clear"), "pattern forgotten")
        if steps:
            for line in pattern.commands(steps):
                send(line)
            reply = s.call("show", on=args.on, line="scene custom")  # a daemon now knows that this look is wanted
            if args.save:
                return report(args, s.call("save", on=args.on), "saved, it plays without a computer too")
            return report(args, reply, "playing, not saved yet (--save)")
        if args.save:
            raise UsageError("save which pattern? For example: beacon pattern newyear --save")
        rows = []
        for r in send("pattern get"):
            n = int(proto.fields(r["text"])["n"])
            get = [s.call("send", on=r["serial"], line=f"pattern get {i + 1}")["results"][0]["text"] for i in range(n)]
            rows.append({"name": r["name"], "serial": r["serial"], "steps": get})
    if args.json:
        out(json.dumps(rows))
        return 0
    for row in rows:
        out(f"# {row['name']}" + ("" if row["steps"] else ": no pattern"))
        if row["steps"]:
            out(pattern.text(row["steps"]))
    if not any(row["steps"] for row in rows):
        out(f"# ready to use: {', '.join(pattern.READY)}. For example: beacon pattern newyear --save")
    return 0


# ---------------------------------------------------------------- boards
def cmd_name(args: argparse.Namespace) -> int:
    proto.check_name(args.name)
    if dry(args, f"call {args.board} {args.name}"):
        return 0
    with Session(args) as s:
        return report(args, s.call("name", on=args.board, name=args.name), f"named {args.name}")


def cmd_identify(args: argparse.Namespace) -> int:
    with Session(args) as s:
        if not args.json and not args.quiet:
            out("Each Beacon blinks its number from the list: blue on the side = tens, white on the tip = ones.")
        return report(args, s.call("identify", on=args.on))


def cmd_config(args: argparse.Namespace) -> int:
    """beacon config [key [value]]: settings on the board."""
    with Session(args) as s:
        if args.value is None:
            return report(args, s.call("send", on=args.on, line=f"get {args.key or 'all'}"))
        if dry(args, f"set {args.key} {args.value} on {args.on or 'all'}"):
            return 0
        return report(
            args, s.call("send", on=args.on, line=f"set {args.key} {args.value}"), f"{args.key} = {args.value}"
        )


def cmd_send(args: argparse.Namespace) -> int:
    with Session(args) as s:
        return report(args, s.call("send", on=args.on, line=" ".join(args.line)))


# ---------------------------------------------------------------- flashing
def cmd_flash(args: argparse.Namespace) -> int:
    from . import flash

    image = flash.image_file(args.image)
    build = flash.check_image(image.read_bytes())
    say = _to_stderr if args.json else out
    results: list[flash.Outcome] = []
    if not args.dry_run:
        _release(600)
    try:
        ports, waiting, foreign = flash.targets(args.on, args.all)
        jobs: list[Any] = [*waiting, *ports]
        say(f"Image: {image}, {image.stat().st_size} bytes, build {build}")
        for f in foreign:
            say(f"Left alone: {f.serial} at {f.path} is in a boot loader, but it is not a Beacon.")
        if not jobs:
            say("No Beacon found.\n  A new board: plug it in, it starts its boot loader by itself.")
            say("  A board that hangs: hold the touch key while you plug it in, for 5 seconds.")
            return 3
        say(f"To flash: {len(waiting)} in the boot loader, {len(ports)} running.")
        if args.dry_run:
            for x in jobs:
                say(f"would flash {x.serial}")
            return 0
        _flash_all(image, build, jobs, results, say)
    finally:
        if not args.dry_run:
            _release(0)
    if args.json:
        out(json.dumps([r.__dict__ for r in results]))
    else:
        out()
        out(f"{'BOARD':<26} RESULT")
        for r in results:
            out(f"{r.serial:<26} {'' if r.ok else 'FAILED: '}{r.text}")
        if any(r.first for r in results):
            out('\nNow unplug every board marked "written and read back" and plug it in again.')
            out("A new chip starts its firmware only after that. Each one shows its six colours once:")
            out("tip red, green, blue, then side red, green, blue. A missing colour is a bad solder joint.")
    return 0 if all(r.ok for r in results) else 1


def _to_stderr(text: str = "") -> None:
    print(text, file=sys.stderr, flush=True)


def _release(seconds: int) -> None:
    """The daemon lets go of the ports, or takes them back."""
    from . import ipc

    if c := ipc.connect():
        c.call({"op": "release", "seconds": seconds})
        c.close()


def _flash_all(image: Path, build: str, jobs: list[Any], results: list[Any], print_line: Any) -> None:
    from . import flash

    for i, job in enumerate(jobs, 1):
        tag = f"[{i}/{len(jobs)}] {job.serial}"

        def say(text: str, tag: str = tag) -> None:
            print_line(f"{tag}: {text}")

        try:
            loader = job
            if not isinstance(job, flash.Loader):
                say("going to the boot loader")
                loader = flash.to_loader(job)
                if loader is None:
                    raise BeaconError("the boot loader did not appear")
            flash.write(loader, image, say)
            say("starting")
            flash.leave(loader)
            started = flash._wait(lambda path=loader.path: _running(path, build), 6)
            if started:
                results.append(flash.Outcome(job.serial, True, f"ok, runs as {started}"))
            else:
                results.append(flash.Outcome(job.serial, True, "ok, written and read back", first=True))
        except BeaconError as e:
            results.append(flash.Outcome(job.serial, False, str(e)))
        say(results[-1].text)


def _running(usb_path: str, build: str) -> str | None:
    """The name of the Beacon that now runs at this USB place with this build."""
    from serial.tools import list_ports

    from .device import Beacon, find_ports

    here = {p.device for p in list_ports.comports() if p.location and p.location.split(":")[0] == usb_path}
    for port in find_ports(simulated=False):
        if port.path in here:
            with contextlib.suppress(BeaconError), Beacon(port) as b:
                if b.id.get("build") == build:
                    return b.label
    return None


# ---------------------------------------------------------------- simulator
def cmd_sim(args: argparse.Namespace) -> int:
    from .sim import Rack, draw

    if not 1 <= args.count <= 64:
        raise UsageError("1 to 64 boards")
    with Rack(args.count) as rack:
        show = sys.stdout.isatty() and not args.headless
        out(f"{args.count} virtual Beacons are plugged in. Other terminal: beacon list, beacon scene aurora")
        out("Keys: 1-9 touch a board, q ends." if show else "Ctrl-C ends.")
        end = time.monotonic() + args.seconds if args.seconds else None
        with _keys(show) as key, contextlib.suppress(KeyboardInterrupt):
            if show:
                out("\x1b[?25l")
            while end is None or time.monotonic() < end:
                if show:
                    lines = draw(rack)
                    sys.stdout.write(lines + f"\x1b[{lines.count(chr(10))}A\r")
                    sys.stdout.flush()
                time.sleep(0.04 if show else 0.2)
                k = key()
                if k == "q":
                    break
                if k.isdigit() and k != "0" and int(k) <= len(rack.boards):
                    rack.touch(list(rack.boards)[int(k) - 1])
        if show:
            rows = (args.count + 4) // 5 * 5
            out("\x1b[?25h" + "\n" * rows)
    return 0


@contextlib.contextmanager
def _keys(active: bool) -> Any:
    """Single key presses without Enter, where the terminal allows it."""
    if not active or not sys.stdin.isatty() or os.name != "posix":
        yield lambda: ""
        return
    import select
    import termios
    import tty

    old = termios.tcgetattr(sys.stdin)
    tty.setcbreak(sys.stdin)
    try:
        yield lambda: sys.stdin.read(1) if select.select([sys.stdin], [], [], 0)[0] else ""
    finally:
        termios.tcsetattr(sys.stdin, termios.TCSADRAIN, old)


# ---------------------------------------------------------------- arguments
def _scene_options(p: argparse.ArgumentParser) -> None:
    p.add_argument("--color")
    p.add_argument("--color2")
    p.add_argument("--speed", help="10..400 percent; 0.6 means 60")
    p.add_argument("--level", help="0..100 percent")
    p.add_argument("--seed")
    p.add_argument("--phase", help="place in the set, 0..999")
    p.add_argument("--n", help="a number the scene understands")
    p.add_argument("--text", help="for morse")


def parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="print data as JSON")
    common.add_argument("-q", "--quiet", action="store_true")
    where = argparse.ArgumentParser(add_help=False)
    where.add_argument(
        "--on", "--group", metavar="WHO", help="a name, a serial, a group, several with commas; default all"
    )
    write = argparse.ArgumentParser(add_help=False)
    write.add_argument("--dry-run", action="store_true", help="only say what would be done")

    p = argparse.ArgumentParser(prog="beacon", description="Control ZE Beacon lamps.")
    p.add_argument("--version", action="version", version=f"beacon {__version__}")
    sub = p.add_subparsers(dest="command", metavar="COMMAND", required=True)

    def add(name: str, run: Any, text: str, *parents: argparse.ArgumentParser) -> argparse.ArgumentParser:
        q = sub.add_parser(name, help=text, description=text, parents=[common, *parents])
        q.set_defaults(run=run)
        return q

    add("list", cmd_list, "show all Beacons", where)
    add("status", cmd_status, "show everything a Beacon reports", where)
    add("scenes", cmd_scenes, "list scenes and states", where)
    q = add("set", cmd_set, "a plain colour: beacon set all '#ff8800' --fade 500", where, write)
    q.add_argument("target", nargs="?", default="all", help="who, default all")
    q.add_argument("color", help="RRGGBB or a name such as warm, gold, red")
    q.add_argument("--fade", type=int, default=300, metavar="MS")
    q.add_argument("--led", choices=("tip", "side", "all"), default="all")
    q.add_argument("--ttl", type=int, metavar="S", help="fall back after so many seconds")
    q = add("scene", cmd_scene, "start a scene: beacon scene garland --speed 60", where, write)
    q.add_argument("name")
    _scene_options(q)
    q = add("state", cmd_state, "show a state: idle, working, waiting, done, error, busy, notice", where)
    q.add_argument("name")
    q.add_argument("--ttl", type=int, default=30, metavar="S", help="ends after so many seconds, default 30")
    q.add_argument("--n", type=int, default=0, help="helpers at work")
    q.add_argument("--source", default="cli", help="who says so")
    add("clear", simple("clear", "cleared"), "back to the saved look", where)
    add("on", simple("on", "on"), "light on", where)
    add("off", simple("off", "off"), "light off", where)
    q = add("bright", cmd_bright, "brightness 0..100, until the board is unplugged; 'beacon save' keeps it", where)
    q.add_argument("percent", type=int)
    add("save", cmd_save, "make the present look the one without a computer", where, write)
    q = add(
        "pattern",
        cmd_pattern,
        "blinking of your own, played without a computer: beacon pattern 'red green 300 700; green red 300 700' --save",
        where,
        write,
    )
    q.add_argument("what", nargs="?", help="steps 'TIP SIDE FADE HOLD; ...', a file with them, newyear, lights or glow")
    q.add_argument("--save", action="store_true", help="keep it on the board and play it without a computer")
    q.add_argument("--clear", action="store_true", help="forget the pattern of the board")
    q = add("name", cmd_name, "give a board a name: beacon name 1A2B3C4D tree-1", write)
    q.add_argument("board")
    q.add_argument("name")
    add("identify", cmd_identify, "each board blinks its number", where)
    q = add(
        "config", cmd_config, "settings on the board: name scene idle bright limit gain touch touch_step", where, write
    )
    q.add_argument("key", nargs="?")
    q.add_argument("value", nargs="?")
    add("selftest", simple("selftest", "selftest"), "each of the six colours for 0.4 s", where)
    q = add("send", cmd_send, "one line of the protocol, as it is", where)
    q.add_argument("line", nargs="+")
    q = add("flash", cmd_flash, "write the firmware to new and running Beacons", where, write)
    q.add_argument("--all", action="store_true", help="every Beacon that is plugged in")
    q.add_argument("--image", metavar="FILE", help="default: firmware/build/ze_beacon.bin")
    q = add("sim", cmd_sim, "virtual Beacons to try everything without hardware")
    q.add_argument("--count", type=int, default=15)
    q.add_argument("--headless", action="store_true", help="draw nothing")
    q.add_argument("--seconds", type=float, help="end after this time")
    from . import cli_more

    cli_more.register(add, where, write)
    return p


def _speed(args: argparse.Namespace) -> None:
    speed = getattr(args, "speed", None)
    if speed is not None:
        try:
            x = float(speed)
        except ValueError:
            raise UsageError("speed is a number") from None
        args.speed = round(x * 100 if x < 5 else x)


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        _speed(args)
        return args.run(args) or 0
    except BeaconError as e:
        if getattr(args, "json", False):
            out(json.dumps({"ok": False, "error": str(e), "kind": type(e).__name__}))
        else:
            print(f"beacon: {e}", file=sys.stderr)
        return e.exit_code
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0


if __name__ == "__main__":
    sys.exit(main())
