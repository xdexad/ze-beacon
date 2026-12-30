"""GitHub Actions: a broken main branch is red until it is repaired. Asks with the login of "gh", no token of our own.

[github]
repos = ["owner/name"]
branch = "main"
every = "1m"
running = true        # also show "working" while a run is on its way"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from typing import Any

from ..rules import seconds
from . import Adapter, Broken

BAD = ("failure", "timed_out", "startup_failure")


def verdict(runs: list[dict[str, Any]]) -> str:
    """The state of a branch from its runs, newest first: per workflow the last run that has an opinion counts."""
    seen: dict[str, str] = {}
    running = False
    for r in runs:
        if r.get("status") != "completed":
            running = True
        elif r.get("conclusion") in ("success", *BAD):
            seen.setdefault(str(r.get("workflow_id")), r["conclusion"])
    if any(c in BAD for c in seen.values()):
        return "error"
    return "working" if running else "good"


class Listener(Adapter):
    name = "github"

    def run(self) -> None:
        repos = self.settings.get("repos", [])
        if not repos or not all(re.fullmatch(r"[\w.-]+/[\w.-]+", str(r)) for r in repos):
            raise Broken('needs repos = ["owner/name"]')
        if not shutil.which("gh"):
            raise Broken("needs the GitHub command line, gh, with a login")
        branch = str(self.settings.get("branch", "main"))
        if not re.fullmatch(r"[\w./-]+", branch):
            raise Broken("a strange name for a branch")
        every = max(seconds(self.settings.get("every", "1m")), 20)
        last: dict[str, str] = {}
        while not self.stop.is_set():
            for repo in repos:
                self._look(repo, branch, every, last)
            self.status = ", ".join(f"{r}: {s}" for r, s in last.items())
            self.stop.wait(every)

    def _look(self, repo: str, branch: str, every: int, last: dict[str, str]) -> None:
        path = f"repos/{repo}/actions/runs?branch={branch}&per_page=30&exclude_pull_requests=true"
        p = subprocess.run(["gh", "api", path], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
        if p.returncode:
            last[repo] = "no answer"
            return
        state = verdict(json.loads(p.stdout).get("workflow_runs", []))
        request = {
            "op": "state",
            "source": f"github:{repo}",
            "kind": "github",
            "name": repo,
            "on": self.settings.get("on"),
        }
        if state == "error" or (state == "working" and self.settings.get("running", True)):
            self.daemon.handle({**request, "state": state, "ttl": every * 3 + 60})
        elif state == "good" and last.get(repo) in ("error", "working"):
            self.daemon.handle({**request, "state": "done", "ttl": 120})
        last[repo] = state
