"""Agent hooks, the installer, commands that hold a state, the MCP server."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time

import pytest
from test_daemon import shows, until

from ze_beacon import hook, hook_install, ipc, jobs, mcp
from ze_beacon.daemon import Daemon
from ze_beacon.errors import UsageError
from ze_beacon.sim import Rack

BEACON = [sys.executable, "-m", "ze_beacon"]


@pytest.fixture
def served(own_world):
    """A daemon on its socket with two boards, for commands in processes of their own."""
    with Rack(2) as rack:
        d = Daemon(settings={}).start()
        server = ipc.Server(d.handle)
        until(lambda: len(d.lamps) == 2, why="2 lamps")
        try:
            yield rack, d
        finally:
            server.close()
            d.close()


def event(name, session="s1", **more):
    return {"hook_event_name": name, "session_id": session, "cwd": "/work/a", **more}


def tell(d, *args, **more):
    request = hook.request(event(*args, **more))
    if request:
        d.handle(request)


def state(d, session="s1"):
    s = d.book.sources.get(f"claude:{session}")
    return s and s.state


# ---------------------------------------------------------------- events
@pytest.mark.parametrize(
    ("name", "more", "expected"),
    [
        ("SessionStart", {}, "idle"),
        ("UserPromptSubmit", {}, "working"),
        ("PreToolUse", {}, "working"),
        ("PostToolUse", {}, "working"),
        ("PermissionRequest", {}, "waiting"),
        ("Notification", {"notification_type": "permission_prompt"}, "waiting"),
        ("Notification", {"notification_type": "idle_prompt"}, "waiting"),
        ("Notification", {"notification_type": "agent_needs_input"}, "waiting"),
        ("Notification", {"notification_type": "elicitation_dialog"}, "waiting"),
        ("Stop", {}, "done"),
        ("Stop", {"background_tasks": []}, "done"),
        ("Stop", {"background_tasks": [{"id": 1}]}, "working"),
        ("StopFailure", {"error": "rate_limit"}, "error"),
        ("SessionEnd", {}, "gone"),
    ],
)
def test_event_to_state(name, more, expected):
    assert hook.request(event(name, **more))["state"] == expected


def test_events_that_say_nothing():
    assert hook.request(event("Notification", notification_type="auth_success")) is None
    assert hook.request(event("PreCompact")) is None
    assert hook.request({"hook_event_name": "Stop"}) is None
    assert hook.request({"hook_event_name": "Stop", "session_id": 5}) is None


def test_nothing_private_leaves_the_hook():
    secret = "the secret words"
    for name in [*hook_install.EVENTS]:
        e = event(
            name,
            prompt=secret,
            tool_input={"command": secret},
            tool_response=secret,
            last_assistant_message=secret,
            message=secret,
            title=secret,
            error=secret,
            transcript_path=secret,
            notification_type="idle_prompt",
            background_tasks=[{"description": secret}],
            agent_id="a1",
        )
        assert "secret" not in json.dumps(hook.request(e))


def test_helpers_are_counted_by_id(served):
    _, d = served
    tell(d, "UserPromptSubmit")
    for a in ("a", "b", "a"):
        tell(d, "SubagentStart", agent_id=a)
    assert d.book.sources["claude:s1"].n == 2
    assert "n=2" in d.source_line(d.book.sources["claude:s1"])
    tell(d, "SubagentStop", agent_id="a")
    tell(d, "SubagentStop", agent_id="never seen")
    assert d.book.sources["claude:s1"].n == 1
    tell(d, "Stop")
    assert d.book.sources["claude:s1"].n == 0


def test_a_helper_does_not_hide_a_question(served):
    _, d = served
    tell(d, "PermissionRequest")
    tell(d, "PostToolUse", agent_id="a")
    assert state(d) == "waiting"
    tell(d, "PostToolUse")
    assert state(d) == "working"
    tell(d, "PermissionRequest", agent_id="a")
    tell(d, "PostToolUse", agent_id="b")
    assert state(d) == "waiting"
    tell(d, "PostToolUse", agent_id="a")  # its own question is answered
    assert state(d) == "working"


def test_late_events_change_nothing(served):
    _, d = served
    late = {**hook.request(event("PostToolUse")), "at": 10.0}
    d.handle({**hook.request(event("Stop")), "at": 11.0})
    d.handle(late)
    assert state(d) == "done"


def test_the_most_urgent_session_is_shown(served):
    rack, d = served
    tell(d, "UserPromptSubmit", session="one")
    tell(d, "PermissionRequest", session="two")
    until(lambda: shows(rack, 1)["scene"].startswith("waiting"), why="waiting wins")
    tell(d, "SessionEnd", session="two")
    until(lambda: shows(rack, 1)["scene"].startswith("working"), why="the other one")


def test_a_lamp_for_each_session(served):
    rack, d = served
    d.settings = {"agents": {"layout": "session"}}
    tell(d, "UserPromptSubmit", session="one")
    tell(d, "StopFailure", session="two")
    until(lambda: shows(rack, 1)["scene"].startswith("working"), why="first")
    until(lambda: shows(rack, 2)["scene"].startswith("error"), why="second")


def test_a_killed_agent_leaves_no_state(served):
    _, d = served
    p = subprocess.Popen(["sleep", "30"])
    d.handle({**hook.request(event("UserPromptSubmit")), "pid": p.pid})
    d.handle({**hook.request(event("Stop", session="s2")), "pid": p.pid})
    p.kill()
    p.wait()
    until(lambda: state(d) is None, why="buried")
    assert state(d, "s2") == "done"


def test_the_end_of_a_single_answer_keeps_done(served):
    _, d = served
    tell(d, "Stop")
    tell(d, "SessionEnd", reason="other")
    assert state(d) == "done"
    tell(d, "SessionEnd", reason="prompt_input_exit")
    assert state(d) is None
    tell(d, "UserPromptSubmit")
    tell(d, "SessionEnd", reason="other")
    assert state(d) is None


# ---------------------------------------------------------------- the command
def run_hook(data: bytes):
    start = time.monotonic()
    p = subprocess.run([*BEACON, "hook", "claude"], input=data, capture_output=True, timeout=10)
    return p, time.monotonic() - start


@pytest.mark.parametrize(
    "data", [b"", b"{", b"[]", b"null", b'"x"', b"\xff\xfe\x00", b"{}", b"9" * 5000, b"[" * 100000]
)
def test_broken_input_is_silent(data):
    p, _ = run_hook(data)
    assert (p.returncode, p.stdout, p.stderr) == (0, b"", b"")


def test_the_hook_command(served):
    _, d = served
    times = []
    for name in ("SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop"):
        p, t = run_hook(json.dumps(event(name)).encode())
        assert (p.returncode, p.stdout, p.stderr) == (0, b"", b"")
        times.append(t)
    assert state(d) == "done"
    assert min(times) < 0.5  # a loaded test machine; measured by hand: below 0.1 s


# ---------------------------------------------------------------- the installer
FOREIGN = {
    "model": "opus",
    "hooks": {
        "Stop": [{"hooks": [{"type": "command", "command": "say ready"}]}],
        "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "check"}]}],
    },
    "permissions": {"allow": ["Read"]},
}


def test_install_and_uninstall_leave_everything_else(tmp_path):
    path = tmp_path / ".claude" / "settings.json"
    path.parent.mkdir()
    path.write_text(json.dumps(FOREIGN))
    path.chmod(0o600)
    assert hook_install.change(path, True, yes=True, dry_run=False) == 0
    new = json.loads(path.read_text())
    assert set(new["hooks"]) == set(hook_install.EVENTS)
    assert new["hooks"]["Stop"][0] == FOREIGN["hooks"]["Stop"][0] and len(new["hooks"]["Stop"]) == 2
    assert new["model"] == "opus" and path.stat().st_mode & 0o777 == 0o600
    copies = list(path.parent.glob("*.beacon-backup"))
    assert len(copies) == 1 and json.loads(copies[0].read_text()) == FOREIGN
    assert hook_install.with_ours(new, hook_install.command()) == new  # twice is once
    hook_install.change(path, False, yes=True, dry_run=False)
    assert json.loads(path.read_text()) == FOREIGN


def test_install_from_nothing_and_back(tmp_path):
    path = tmp_path / "x" / "settings.json"
    hook_install.change(path, True, yes=True, dry_run=False)
    assert all(
        h["hooks"][0]["timeout"] == 5 for groups in json.loads(path.read_text())["hooks"].values() for h in groups
    )
    hook_install.change(path, False, yes=True, dry_run=False)
    assert json.loads(path.read_text()) == {}


def test_install_asks_and_a_dry_run_writes_nothing(tmp_path, monkeypatch):
    path = tmp_path / "settings.json"
    assert hook_install.change(path, True, yes=False, dry_run=True) == 0
    monkeypatch.setattr(sys, "stdin", open(os.devnull))
    with pytest.raises(UsageError):
        hook_install.change(path, True, yes=False, dry_run=False)
    assert not path.exists()
    path.write_text("{ // a comment\n}")
    with pytest.raises(UsageError):
        hook_install.change(path, True, yes=True, dry_run=False)
    assert path.read_text() == "{ // a comment\n}"


def test_a_symbolic_link_stays_one(tmp_path):
    real = tmp_path / "dotfiles.json"
    real.write_text("{}")
    link = tmp_path / "settings.json"
    link.symlink_to(real)
    hook_install.change(link, True, yes=True, dry_run=False)
    assert link.is_symlink() and "hooks" in json.loads(real.read_text())


def test_the_plugin_has_the_same_hooks():
    root = os.path.join(os.path.dirname(__file__), "..", "integrations", "claude-code-plugin")
    with open(os.path.join(root, "hooks", "hooks.json")) as f:
        hooks = json.load(f)["hooks"]
    assert set(hooks) == set(hook_install.EVENTS)
    with open(os.path.join(root, ".claude-plugin", "plugin.json")) as f:
        assert json.load(f)["name"] == "ze-beacon"


# ---------------------------------------------------------------- run, timer
def test_run_passes_the_exit_code(served):
    _, d = served
    p = subprocess.run(
        [*BEACON, "run", "--", sys.executable, "-c", "print('hi'); raise SystemExit(7)"], capture_output=True
    )
    assert p.returncode == 7 and p.stdout.strip() == b"hi"
    assert [s.state for s in d.book.sources.values()] == ["error"]
    assert subprocess.run([*BEACON, "run", "--", "true"]).returncode == 0
    assert subprocess.run([*BEACON, "run", "--", "no-such-program"], capture_output=True).returncode == 2


def test_run_works_without_any_lamp():
    assert subprocess.run([*BEACON, "run", "--", "sh", "-c", "exit 3"]).returncode == 3


def test_run_holds_working_and_passes_signals(served):
    _, d = served
    p = subprocess.Popen([*BEACON, "run", "--", "sleep", "30"])
    until(lambda: [s.state for s in d.book.sources.values()] == ["working"], why="working")
    p.send_signal(signal.SIGTERM)
    assert p.wait(5) == 128 + signal.SIGTERM
    until(lambda: [s.state for s in d.book.sources.values()] == ["error"], why="error")


def test_timer(served):
    _, d = served
    assert jobs.seconds("25m") == 1500 and jobs.seconds("1h30m") == 5400 and jobs.seconds("45s") == jobs.seconds("45")
    for bad in ("", "0", "abc", "5x", "30h"):
        with pytest.raises(UsageError):
            jobs.seconds(bad)
    assert subprocess.run([*BEACON, "timer", "1s", "-q"]).returncode == 0
    assert [s.state for s in d.book.sources.values()] == ["notice"]


# ---------------------------------------------------------------- MCP
def test_mcp_server(served):
    _rack, d = served
    ask = [
        {"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}}},
        {"method": "notifications/initialized"},
        {"id": 2, "method": "tools/list"},
        {"id": 3, "method": "tools/call", "params": {"name": "set_state", "arguments": {"state": "waiting"}}},
        {"id": 4, "method": "tools/call", "params": {"name": "list_beacons"}},
        {"id": 5, "method": "tools/call", "params": {"name": "set_scene", "arguments": {"scene": "a\nsave"}}},
        {"id": 6, "method": "tools/call", "params": {"name": "flash"}},
        {"id": 7, "method": "nonsense"},
        {"id": 8, "method": "tools/call", "params": {"name": "notify", "arguments": {"color": "gold"}}},
    ]
    text = "".join(json.dumps({"jsonrpc": "2.0", **m}) + "\n" for m in ask) + "{broken\n"
    p = subprocess.run([*BEACON, "mcp"], input=text, capture_output=True, text=True, timeout=20)
    replies = [json.loads(line) for line in p.stdout.splitlines()]
    assert [r["id"] for r in replies] == [1, 2, 3, 4, 5, 6, 7, 8, None]
    by = {r["id"]: r for r in replies}
    assert by[1]["result"]["protocolVersion"] == "2025-06-18"
    assert {t["name"] for t in by[2]["result"]["tools"]} == {"list_beacons", "set_state", "set_scene", "notify"}
    assert "sim-1" in by[4]["result"]["content"][0]["text"]
    assert by[5]["result"]["isError"] and by[6]["result"]["isError"]
    assert by[7]["error"]["code"] == -32601
    assert d.book.sources["mcp"].state == "waiting" and d.book.sources["mcp:notify"].look


def test_mcp_never_writes_to_the_board():
    asked = []
    s = mcp.Server(lambda r: asked.append(r) or {"boards": []})
    for t in mcp.TOOLS:
        s.tool(t["name"], {"state": "done", "scene": "candle"})
    assert {r["op"] for r in asked} <= {"list", "state", "show"}
