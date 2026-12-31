"""The commands around the daemon: many boards, shows, integrations."""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
import time
from typing import Any

from . import config, ipc
from .errors import BeaconError, NotFound, UsageError


def _session(args: argparse.Namespace) -> Any:
    from .cli import Session

    return Session(args)


def _daemon() -> ipc.Client:
    c = ipc.connect()
    if c is None:
        raise BeaconError("this needs the daemon. Start it in another terminal: beacon daemon")
    return c


def _call(op: str, **request: Any) -> dict[str, Any]:
    from .service import raise_error

    c = _daemon()
    try:
        reply = c.call({"op": op, **request})
    finally:
        c.close()
    if not reply.get("ok"):
        raise_error(reply)
    return reply


# ---------------------------------------------------------------- daemon
def cmd_daemon(args: argparse.Namespace) -> int:
    from . import daemon

    if args.stop:
        _call("quit")
        print("daemon stopped")
        return 0
    if args.reload:
        _call("reload")
        print("configuration read again")
        return 0
    if args.status:
        c = ipc.connect()
        info = c.call({"op": "version"}) if c else {"daemon": False}
        if c:
            c.close()
        print(json.dumps(info) if args.json else f"runs, process {info['pid']}" if c else "does not run")
        return 0 if c else 3
    return daemon.run(args.verbose)


def cmd_sources(args: argparse.Namespace) -> int:
    reply = _call("sources")
    if args.json:
        print(json.dumps(reply))
        return 0
    if not reply["sources"]:
        print("Nobody reports a state.")
    for s in reply["sources"]:
        seen = " (acknowledged)" if s["acknowledged"] else ""
        print(f"{s['state']:<8} {s['name']:<40} for {s['for']} s, ends in {s['expires_in']} s{seen}")
    return 0


# ---------------------------------------------------------------- order and groups
def cmd_arrange(args: argparse.Namespace) -> int:
    with _session(args) as s:
        boards = {b["serial"]: b["name"] for b in s.call("list", on=args.on)["boards"]}
        if not boards:
            raise NotFound("no Beacon found")
        cursor = s.call("touches", after=None)["after"]
        s.call("hold", on=args.on)
        order: list[str] = []
        end = time.monotonic() + args.wait
        try:
            s.call("send", on=args.on, line="rgb all 0818ff 300")
            print(f"Touch the {len(boards)} Beacons one after the other, from left to right. Ctrl-C ends.", flush=True)
            while len(order) < len(boards) and time.monotonic() < end:
                reply = s.call("touches", after=cursor, wait=1)
                cursor = reply["after"]
                for e in reply["events"]:
                    if e["event"] == "touch down" and e["serial"] in boards and e["serial"] not in order:
                        order.append(e["serial"])
                        s.call("send", on=e["serial"], line="rgb all 10d030 150")
                        print(f"{len(order):>3}  {boards[e['serial']]}", flush=True)
        except KeyboardInterrupt:
            print()
        finally:
            with contextlib.suppress(BeaconError):
                s.call("unhold")
        if not order:
            print("Nothing touched, the old order stays.")
            return 1
        if args.dry_run:
            print("would save: " + ", ".join(boards[x] for x in order))
            return 0
        path = s.call("order", serials=order)["file"]
        print(f"Saved in {path}. Now try: beacon scene chase")
        if len(order) < len(boards):
            print(f"{len(boards) - len(order)} were not touched and come last.")
    return 0


def cmd_group(args: argparse.Namespace) -> int:
    if args.name is None:
        groups = config.groups()
        if args.json:
            print(json.dumps(groups))
        for name, members in groups.items() if not args.json else ():
            print(f"{name}: {', '.join(members)}")
        return 0
    with _session(args) as s:
        if not args.remove and not args.on:
            raise UsageError("say who: beacon group window --on tree-1,tree-2")
        s.call("group", name=args.name, on=args.on, remove=args.remove)
    print(f"group {args.name} {'removed' if args.remove else 'saved'}")
    return 0


# ---------------------------------------------------------------- shows
def cmd_newyear(args: argparse.Namespace) -> int:
    from . import newyear

    plan = newyear.Plan.make(args.at, args.rehearse)
    when = time.strftime("%H:%M:%S", time.localtime(plan.midnight))
    if plan.midnight < time.time():
        when += " (it has passed, so the lamps begin with what comes after it)"
    if args.dry_run:
        print(f"midnight at {when}, gold until {time.strftime('%H:%M', time.localtime(plan.end))}")
        return 0
    request = {"at": args.at, "rehearse": args.rehearse, "on": args.on}
    text = "The rehearsal takes one minute" if args.rehearse else "Runs until the morning; stop it with: beacon stop"
    if c := ipc.connect():
        c.close()
        reply = _call("newyear", **request)
        print(f"{reply['boards']} Beacons, midnight at {when}. {text}.")
        return 0
    from . import daemon

    print(f"Midnight at {when}. {text}. No daemon runs, so keep this window open.", flush=True)

    def ready(d: daemon.Daemon) -> None:
        end = time.monotonic() + 5
        while not d.lamps and time.monotonic() < end:
            time.sleep(0.1)
        reply = d.handle({"op": "newyear", **request})
        if not reply["ok"]:
            d._stop.set()
            raise BeaconError(reply["error"])
        if args.rehearse:
            import threading

            threading.Timer(plan.end - time.time() + 1, d._stop.set).start()

    return daemon.run(on_ready=ready)


def cmd_stop(args: argparse.Namespace) -> int:
    stopped = _call("stop", show=args.show)["stopped"]
    print("stopped: " + ", ".join(stopped) if stopped else "nothing runs")
    return 0


# ---------------------------------------------------------------- states held by commands
def cmd_run(args: argparse.Namespace) -> int:
    from . import jobs

    argv = args.argv[1:] if args.argv[:1] == ["--"] else args.argv
    return jobs.run(argv, args.on, args)


def cmd_timer(args: argparse.Namespace) -> int:
    from . import jobs

    return jobs.timer(args.time, args.on, args)


def cmd_event(args: argparse.Namespace) -> int:
    with _session(args) as s:
        s.call("state", source=args.source, state=args.state, ttl=args.ttl, n=args.n, on=args.on, kind="event")
    return 0


def cmd_progress(args: argparse.Namespace) -> int:
    if not 0 <= args.percent <= 100:
        raise UsageError("progress is 0 to 100")
    with _session(args) as s:
        s.call(
            "state",
            source=args.source,
            state="working",
            ttl=args.ttl,
            on=args.on,
            look=f"scene progress n={args.percent}",
        )
    return 0


def cmd_celebrate(args: argparse.Namespace) -> int:
    with _session(args) as s:
        s.call(
            "state", source="celebrate", state="notice", ttl=args.seconds, on=args.on, look="scene fireworks speed=130"
        )
    return 0


# ---------------------------------------------------------------- agents
def cmd_hook(args: argparse.Namespace) -> int:
    from . import hook_install

    if args.agent != "claude":
        raise UsageError("only 'claude' has an adapter. For other tools: beacon event --source NAME --state STATE")
    if args.action == "claude":
        raise UsageError("beacon hook install claude, or beacon hook uninstall claude")
    path = hook_install.settings_path(args.project)
    return hook_install.change(path, args.action == "install", args.yes, args.dry_run)


def cmd_mcp(args: argparse.Namespace) -> int:
    from . import mcp

    def call(request: dict[str, Any]) -> dict[str, Any]:
        with _session(args) as s:  # a new look each time: the daemon may come and go
            return s.call(request.pop("op"), **request)

    mcp.Server(call).serve()
    return 0


# ---------------------------------------------------------------- rules and quiet
def cmd_rules(args: argparse.Namespace) -> int:
    from . import paths
    from .rules import EXAMPLE, Rules

    path = paths.config_file()
    if args.example:
        print(EXAMPLE, end="")
        return 0
    if args.watch:
        return _watch(args)
    rules = Rules(config.load())
    if args.test:
        event = dict(w.partition("=")[::2] for w in args.test)
        rule = rules.find(event)
        print(f"rule {rule.number}: {_rule_text(rule)}" if rule else "no rule fits")
        return 0 if rule else 1
    if not path.exists():
        print(f"There is no {path} yet. Begin with: beacon rules --example")
        return 0
    print(path)
    for r in rules.rules:
        when = ", ".join(f"{k} = {' or '.join(v)}" for k, v in r.when.items())
        print(f"{r.number:>3}  {when}  ->  {_rule_text(r)}")
    if q := rules.quiet:
        now = ", now" if rules.quiet_now() else ""
        print(f"quiet from {q.begin:%H:%M} to {q.end:%H:%M} at {q.level} %{now}")
    print("No mistakes found.")
    return 0


def _rule_text(r: Any) -> str:
    if r.nothing:
        return "nothing"
    words = [r.look or f"state {r.state or 'as it is'}"]
    words += [f"on {r.on}"] if r.on else []
    words += [f"for {r.lasts} s"] if r.lasts else []
    words += ["also in quiet hours"] if r.always else []
    return ", ".join(words)


def _watch(args: argparse.Namespace) -> int:
    """Shows the names that rules can use, as they come."""
    print("Events as they come, without any text of a message. Ctrl-C ends.", flush=True)
    last = max((e["id"] for e in _call("seen")["events"]), default=0)
    while True:
        for e in _call("seen", after=last)["events"]:
            last = e["id"]
            words = " ".join(f"{k}={v}" for k, v in e["event"].items())
            took = f"rule {e['rule']}" + (", quiet hours" if e["quiet"] else "") if e["rule"] else "no rule"
            print(json.dumps(e) if args.json else f"{words}  ({took})", flush=True)
        time.sleep(0.5)


def cmd_dnd(args: argparse.Namespace) -> int:
    from .rules import seconds

    wish = {"on": 7 * 86400, "off": 0, None: None}
    s = wish[args.time] if args.time in wish else seconds(args.time)
    reply = _call("dnd", seconds=s)
    if args.json:
        print(json.dumps(reply))
        return 0
    until = reply["dnd_until"]
    text = f"do not disturb until {time.strftime('%a %H:%M', time.localtime(until))}" if until else "off"
    print(text + (", quiet hours now" if reply["quiet"] else ""))
    return 0


def cmd_secret(args: argparse.Namespace) -> int:
    import getpass

    from . import secret

    if args.action == "list":
        for name in secret.NAMES:
            try:
                there = "there" if secret.get(name) else "-"
            except secret.Locked as e:
                there = str(e)
            print(f"{name:<10} {there}")
        return 0
    if not args.name:
        raise UsageError(f"which one? {', '.join(secret.NAMES)}")
    if args.action == "remove":
        secret.put(args.name, None)
        print("removed from the keyring")
        return 0
    if args.new:
        import secrets

        value = secrets.token_urlsafe(24)
        secret.put(args.name, value)
        print(
            f"A new token is in the keyring. Read it there, or: secret-tool lookup service {secret.SERVICE} username {args.name}"
        )
        return 0
    value = getpass.getpass(f"Token or password for {args.name} (not shown): ").strip()
    if not value:
        raise UsageError("empty, nothing changed")
    secret.put(args.name, value)
    print("It is in the keyring. Restart the daemon to use it.")
    return 0


def cmd_adapters(args: argparse.Namespace) -> int:
    reply = _call("adapters")
    if args.json:
        print(json.dumps(reply))
        return 0
    if reply["error"]:
        print(f"config.toml has a mistake: {reply['error']}", file=sys.stderr)
    for name, status in reply["adapters"].items():
        print(f"{name:<14} {status}")
    if not reply["adapters"]:
        print("None. They start when their section is in config.toml, see docs/INTEGRATIONS.md")
    return 0


def cmd_focus(args: argparse.Namespace) -> int:
    from . import jobs

    return jobs.focus(args.work, args.rest, args.rounds, args.on, args)


def cmd_autostart(args: argparse.Namespace) -> int:
    from . import autostart

    return autostart.change(args.action == "install", args.yes, args.dry_run)


def cmd_ui(args: argparse.Namespace) -> int:
    try:
        from .ui import App
    except ImportError as e:
        if "textual" not in str(e):
            raise
        raise UsageError("the terminal app needs textual: pip install 'ze-beacon[ui]'") from e
    return App.start()


# ---------------------------------------------------------------- programs that draw
def cmd_music(args: argparse.Namespace) -> int:
    from . import music

    return music.run(args.mode, args.on, args.stdin, args.seconds, args.quiet)


def cmd_play(args: argparse.Namespace) -> int:
    from . import play

    if args.script is None:
        print("The examples, in " + str(play.examples()))
        for p in sorted(play.examples().glob("*.*")):
            first = p.read_text(encoding="utf-8").partition("\n")[0].lstrip('#-" ').rstrip('" ')
            print(f"  {p.name:<16} {first}")
        return 0
    return play.run(args.script, args.on, args.seconds, args.quiet)


def cmd_doctor(args: argparse.Namespace) -> int:
    from . import doctor

    return doctor.run(args.json)


def register(add: Any, where: argparse.ArgumentParser, write: argparse.ArgumentParser) -> None:
    q = add("daemon", cmd_daemon, "keep all Beacons in step and in repair; needed for shows and several programs")
    q.add_argument("--stop", action="store_true")
    q.add_argument("--status", action="store_true")
    q.add_argument("--reload", action="store_true", help="read the configuration again")
    q.add_argument("-v", "--verbose", action="store_true")
    add("sources", cmd_sources, "who reports which state")
    q = add("arrange", cmd_arrange, "touch the Beacons from left to right to teach their order", where, write)
    q.add_argument("--wait", type=float, default=180, metavar="S")
    q = add("group", cmd_group, "make a group: beacon group window --on tree-1,tree-2", where)
    q.add_argument("name", nargs="?")
    q.add_argument("--remove", action="store_true")
    q = add("newyear", cmd_newyear, "the hour before midnight, countdown, fireworks, gold until morning", where, write)
    q.add_argument("--at", default="00:00", metavar="HH:MM", help="midnight, computer time")
    q.add_argument("--rehearse", action="store_true", help="everything in one minute")
    q = add("stop", cmd_stop, "stop a running show")
    q.add_argument("show", nargs="?")
    q = add("run", cmd_run, "show working, then done or error: beacon run -- make test", where)
    q.add_argument("argv", nargs=argparse.REMAINDER, metavar="-- COMMAND")
    q = add("timer", cmd_timer, "the colour drains, a soft signal at the end: beacon timer 25m", where)
    q.add_argument("time")
    q = add("event", cmd_event, "say a state for any tool: beacon event --source build --state error --ttl 600", where)
    q.add_argument("--source", required=True)
    q.add_argument("--state", required=True, help="idle working waiting done error busy notice, or gone")
    q.add_argument("--ttl", type=int, default=30, metavar="S")
    q.add_argument("--n", type=int, help="helpers at work")
    q = add("progress", cmd_progress, "a long job: tip from blue to green: beacon progress 42", where)
    q.add_argument("percent", type=int)
    q.add_argument("--source", default="progress")
    q.add_argument("--ttl", type=int, default=600, metavar="S")
    q = add("celebrate", cmd_celebrate, "fireworks for a release, a merged pull request, a birthday", where)
    q.add_argument("--seconds", type=int, default=20)
    q = add("hook", cmd_hook, "agents: beacon hook install claude, beacon hook uninstall claude", write)
    q.add_argument("action", choices=("install", "uninstall", "claude"))
    q.add_argument("agent", nargs="?", default="claude")
    q.add_argument("--project", metavar="DIR", help="only for this project, not for all")
    q.add_argument("--yes", action="store_true", help="do not ask")
    add("mcp", cmd_mcp, "MCP server on standard input and output, for agents")
    add("ui", cmd_ui, "the terminal app: all lamps, scenes, rules and events on one screen")
    q = add("rules", cmd_rules, "check the rules of config.toml, try them, watch events")
    q.add_argument("--example", action="store_true", help="print a file to begin with")
    q.add_argument("--test", nargs="+", metavar="KEY=VALUE", help="which rule fits: source=notification app=Telegram")
    q.add_argument("--watch", action="store_true", help="print events as they come, to learn their names")
    q = add("dnd", cmd_dnd, "do not disturb: beacon dnd 2h, beacon dnd on, beacon dnd off")
    q.add_argument("time", nargs="?")
    q = add("secret", cmd_secret, "tokens for chats, mail and the webhook, kept in the keyring of the system")
    q.add_argument("action", choices=("set", "remove", "list"))
    q.add_argument("name", nargs="?")
    q.add_argument("--new", action="store_true", help="make a random one, for the webhook")
    add("adapters", cmd_adapters, "what the daemon listens to, and how that goes")
    q = add("focus", cmd_focus, "work and rest in turns: beacon focus --work 25m --rest 5m --rounds 4", where)
    q.add_argument("--work", default="25m")
    q.add_argument("--rest", default="5m")
    q.add_argument("--rounds", type=int, default=4)
    q = add("autostart", cmd_autostart, "start the daemon at login: beacon autostart install", write)
    q.add_argument("action", choices=("install", "uninstall"))
    q.add_argument("--yes", action="store_true", help="do not ask")
    q = add("music", cmd_music, "the lamps follow what the computer plays", where)
    q.add_argument("--mode", choices=("pulse", "vu", "spectrum", "wave"), default="pulse")
    q.add_argument("--stdin", action="store_true", help="samples from standard input: s16le, mono, 22050 Hz")
    q.add_argument("--seconds", type=float, help="end after this time")
    q = add("play", cmd_play, "run a script of your own, .py or .lua; without a name: list the examples", where)
    q.add_argument("script", nargs="?", metavar="SCRIPT", help="a file or the name of an example")
    q.add_argument("--seconds", type=float, help="end after this time")
    add("doctor", cmd_doctor, "look for what is wrong: permissions, ports, hubs, versions")


__all__ = ["register", "sys"]
