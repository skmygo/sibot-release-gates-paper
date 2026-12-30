"""The outside world: a fake GitHub, a fake git, a fake production site, and op threads that run the
real worker routines against them.

Everything the oracles judge is recorded here, independent of what the system believes.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import subprocess
import threading
import time as real_time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

HEALTH_DOWN = 503


@dataclass
class Commit:
    sha: str
    kind: str                      # base | merge | revert
    item: int | None = None
    bad: bool = False
    reverts: str | None = None
    repairs: tuple[str, ...] = ()


@dataclass
class PR:
    number: int
    item: int
    head: str
    bad: bool
    state: str = "OPEN"
    repairs: tuple[str, ...] = ()  # broken commits that this change puts right
    merge_sha: str | None = None
    conflict: bool = False


@dataclass
class Release:
    t: float
    sha: str
    ok: bool
    by: Any


@dataclass
class Repo:
    """One repository plus the site it is released to."""
    name: str
    how: str                       # push | script | none
    build_s: float = 60.0
    self_hosted: bool = False      # the release restarts the dispatcher itself
    main: list[Commit] = field(default_factory=list)
    prs: dict[int, PR] = field(default_factory=dict)
    live: str = ""
    releases: list[Release] = field(default_factory=list)
    unsettled: bool = False        # a release attempt failed since the last successful one
    building: bool = False
    pending: bool = False

    def index(self, sha: str) -> int:
        for i, c in enumerate(self.main):
            if c.sha == sha or (len(sha) >= 7 and c.sha.startswith(sha)):
                return i
        return -1

    def contains(self, old: str, new: str) -> bool:
        a, b = self.index(old), self.index(new)
        return a >= 0 and b >= 0 and a <= b

    def bad_at(self, sha: str) -> list[str]:
        upto = self.main[: self.index(sha) + 1]
        gone = {c.reverts for c in upto if c.kind == "revert"}
        fixed = {sha for c in upto if c.sha not in gone for sha in c.repairs}
        return [c.sha for c in upto if c.kind == "merge" and c.bad and c.sha not in gone | fixed]

    def reverted(self) -> set[str]:
        return {c.reverts for c in self.main if c.reverts}

    @property
    def healthy(self) -> bool:
        return not self.bad_at(self.live)

    @property
    def head(self) -> str:
        return self.main[-1].sha


class WorkerDied(BaseException):
    """The worker process is killed at this point."""


_local = threading.local()


class OpThread:
    """Runs the real `run_op` of the worker in its own thread, one step at a time.

    Every external action (gh, git, deploy command, probe) and every sleep hands control back to the
    simulator, so other machines, the server's timers and faults can interleave with it.
    """

    def __init__(self, sim: Any, mach: Any, payload: dict[str, Any]) -> None:
        self.sim, self.mach, self.payload = sim, mach, payload
        self.go, self.back = threading.Semaphore(0), threading.Semaphore(0)
        self.dead = False
        self.request: tuple[str, Any] | None = None
        self.reply: Any = None
        self.done: tuple[str, dict[str, Any]] | None = None
        self.error: BaseException | None = None
        self.tree: dict[str, Any] = {}
        self.rd = SimpleNamespace(run_id=payload["id"], path=Path("/nonexistent/run"), op_log=Path("/dev/null"),
                                  stop=threading.Event(), chat=self._chat)
        self.thread = threading.Thread(target=self._main, daemon=True)
        self.started = False

    def _chat(self) -> dict[str, Any]:
        ok = self.ask("chat", None)
        if not ok:
            raise urllib.error.URLError("server is down")
        return {"ok": True}

    def _main(self) -> None:
        self.go.acquire()
        _local.op = self
        try:
            if self.dead:
                raise WorkerDied
            worker = self.sim.sut.worker
            self.done = worker.run_op(str(self.payload["op"]), self.payload.get("spec") or {}, Path("/nonexistent"), self.rd,
                                      self.payload.get("item_id"), SimpleNamespace(memory_limit=None))
        except WorkerDied:
            pass
        except BaseException as exc:  # noqa: BLE001 - what RunLoop.run does: report the op as failed
            self.error = exc
            self.done = ("error", {"error": f"{type(exc).__name__}"})
        self.request = None
        self.back.release()

    def ask(self, what: str, arg: Any) -> Any:
        """Called in the op thread: hand an action to the simulator and wait for the answer."""
        self.request = (what, arg)
        self.back.release()
        self.go.acquire()
        if self.dead:
            raise WorkerDied
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply

    def step(self, reply: Any = None) -> tuple[str, Any] | None:
        """Called by the simulator: let the thread run to its next request; None when it has finished."""
        self.reply = reply
        if not self.started:
            self.started = True
            self.thread.start()
        self.go.release()
        self.back.acquire()
        return self.request

    def kill(self) -> None:
        if self.done is None and not self.dead:
            self.dead = True
            if not self.started:
                self.started = True
                self.thread.start()
            self.go.release()
            self.back.acquire()
        self.thread.join(5)


def current() -> OpThread:
    return _local.op


class _Lock:
    """The worker's per-repository release lock, one per simulated machine process."""

    def __init__(self) -> None:
        self.held = False

    def acquire(self, blocking: bool = True, timeout: float = -1) -> bool:
        while self.held:
            current().ask("sleep", max(timeout, 1.0))
            if self.held and timeout >= 0:
                return False
        self.held = True
        return True

    def release(self) -> None:
        self.held = False

    def __enter__(self) -> bool:
        return True

    def __exit__(self, *_: Any) -> None:
        return None


class _Locks:
    def setdefault(self, name: str, _default: Any) -> _Lock:
        return current().mach.locks.setdefault(name, _Lock())


def _result(code: int, out: str = "", err: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess([], code, out, err)


class _Response(io.BytesIO):
    def __init__(self, status: int, body: bytes) -> None:
        super().__init__(body)
        self.status = status


def patch_worker(worker: Any) -> None:
    """Replace the worker module's outside world; its own control flow stays untouched."""

    def gh_json(args: list[str], cwd: Any) -> dict[str, Any]:
        out = current().ask("gh", list(args))
        if isinstance(out, str):
            raise worker.OpError(out)
        return out

    def run(cmd: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        if cmd[:3] == ["gh", "pr", "merge"]:
            return current().ask("merge", list(cmd))
        return _result(0)

    def git(cwd: Any, *args: str, timeout: float = 0) -> subprocess.CompletedProcess[str]:
        return current().ask("git", list(args))

    def git_out(cwd: Any, *args: str, timeout: float = 0) -> str:
        out = git(cwd, *args)
        return out.stdout.strip() if out.returncode == 0 else ""

    def run_shell(cmd: str, cwd: Any, timeout: float, log_path: Any, *_: Any, **__: Any) -> tuple[int | None, bool, str, float]:
        return current().ask("shell", (cmd, timeout))

    def urlopen(req: Any, timeout: float = 0) -> Any:
        url = req.full_url if hasattr(req, "full_url") else str(req)
        status, body = current().ask("probe", url)
        if status is None:
            raise urllib.error.URLError("connection refused")
        if status >= 400:
            raise urllib.error.HTTPError(url, status, "error", {}, io.BytesIO(body))  # type: ignore[arg-type]
        return _Response(status, body)

    worker.gh_json, worker.git, worker.git_out, worker.run_shell = gh_json, git, git_out, run_shell
    worker.ensure_workdir = lambda *_a, **_k: Path("/nonexistent/repo")
    worker.child_env = lambda *_a, **_k: {}
    worker.log = lambda *_a, **_k: None
    worker.is_git = lambda *_a, **_k: True
    if hasattr(worker, "same_repo"):
        worker.same_repo = lambda *_a, **_k: True
    worker.shutil = SimpleNamespace(which=lambda name: f"/usr/bin/{name}")
    worker.subprocess = SimpleNamespace(run=run, CompletedProcess=subprocess.CompletedProcess, DEVNULL=subprocess.DEVNULL,
                                        PIPE=subprocess.PIPE, STDOUT=subprocess.STDOUT, TimeoutExpired=subprocess.TimeoutExpired,
                                        SubprocessError=subprocess.SubprocessError)
    worker.urllib = SimpleNamespace(request=SimpleNamespace(Request=urllib.request.Request, urlopen=urlopen),
                                    error=urllib.error, parse=__import__("urllib.parse").parse)
    worker.time = SimpleNamespace(monotonic=lambda: current().sim.clock.t, time=lambda: current().sim.clock.t,
                                  sleep=lambda s: current().ask("sleep", float(s)), strftime=real_time.strftime,
                                  gmtime=real_time.gmtime, localtime=real_time.localtime)
    worker.WORKDIR_LOCK = _Lock()
    if hasattr(worker, "GUARD_LOCKS"):
        worker.GUARD_LOCKS = _Locks()


SHA_RE = re.compile(r"[0-9a-f]{7,40}$")


class World:
    """GitHub, git and the production sites of every repository in one simulation."""

    def __init__(self, seed: str) -> None:
        self.seed, self.n = seed, 0
        self.repos: dict[str, Repo] = {}
        self.log: list[dict[str, Any]] = []        # every externally visible effect, in order

    def sha(self) -> str:
        self.n += 1
        return hashlib.sha1(f"{self.seed}:{self.n}".encode()).hexdigest()

    def add_repo(self, name: str, how: str, **kw: Any) -> Repo:
        repo = Repo(name, how, **kw)
        base = Commit(self.sha(), "base")
        repo.main.append(base)
        repo.live = base.sha
        repo.releases.append(Release(-1.0, base.sha, True, "initial"))
        self.repos[name] = repo
        return repo

    # ------------------------------------------------------------------ what participants do
    def open_pr(self, repo: Repo, item: int, bad: bool) -> PR:
        self.n += 1
        pr = PR(100 + self.n, item, self.sha(), bad)
        repo.prs[pr.number] = pr
        return pr

    def find_pr(self, repo: Repo, ref: str) -> PR | None:
        match = re.search(r"(\d+)$", ref)
        return repo.prs.get(int(match.group(1))) if match else None

    def view(self, repo: Repo, ref: str) -> dict[str, Any] | str:
        pr = self.find_pr(repo, ref)
        if pr is None:
            return "gh pr view failed: no pull requests found"
        return {"state": pr.state, "mergeable": "CONFLICTING" if pr.conflict else "MERGEABLE", "mergeStateStatus": "",
                "headRefOid": pr.head, "mergeCommit": {"oid": pr.merge_sha} if pr.merge_sha else None}

    def merge(self, repo: Repo, cmd: list[str], t: float) -> tuple[subprocess.CompletedProcess[str], bool]:
        pr = self.find_pr(repo, cmd[3])
        if pr is None:
            return _result(1, err="no pull requests found"), False
        if pr.state == "MERGED":
            return _result(0, "already merged"), False
        want = cmd[cmd.index("--match-head-commit") + 1] if "--match-head-commit" in cmd else None
        if pr.conflict or (want and want != pr.head):
            return _result(1, err="not mergeable"), False
        commit = Commit(self.sha(), "merge", pr.item, pr.bad, repairs=pr.repairs)
        repo.main.append(commit)
        pr.state, pr.merge_sha = "MERGED", commit.sha
        self.log.append({"t": t, "what": "merge", "repo": repo.name, "item": pr.item, "pr": pr.number, "head": pr.head,
                         "sha": commit.sha})
        return _result(0), True

    def git(self, repo: Repo, tree: dict[str, Any], args: list[str], t: float) -> tuple[subprocess.CompletedProcess[str], bool]:
        """Just enough git for the release routine.  Returns (result, did it push to main)."""
        while args and args[0] == "-c":
            args = args[2:]
        cmd = args[0] if args else ""
        if cmd in ("checkout", "worktree"):
            tree.clear()
            tree.update(head=repo.head, local=[])
            return _result(0), False
        head = tree.setdefault("head", repo.head)
        local = tree.setdefault("local", [])
        if cmd == "remote":
            return _result(0, f"https://github.com/example/{repo.name}.git"), False
        if cmd == "config":
            return _result(0, "worker@example.invalid"), False
        if cmd == "merge-base":
            known = {"HEAD": head}
            old, new = args[2], args[3]
            new = known.get(new, repo.head if new.startswith("origin/") else new)
            return _result(0 if repo.contains(old, new) else 1), False
        if cmd == "cat-file":
            return _result(0 if repo.index(args[2].split("^")[0]) >= 0 else 1), False
        if cmd == "log":
            return _result(0, "\n".join(f"This reverts commit {c.reverts}." for c in repo.main if c.reverts)), False
        if cmd == "revert":
            if "--abort" in args:
                local.clear()
                return _result(0), False
            target = repo.index(args[-1])
            if target < 0:
                return _result(1, err="bad revision"), False
            local.append(Commit(self.sha(), "revert", repo.main[target].item, False, repo.main[target].sha))
            return _result(0), False
        if cmd == "rev-parse":
            return _result(0, local[-1].sha if local else head), False
        if cmd == "push":
            if repo.head != head:
                return _result(1, err="non-fast-forward"), False
            if not local:
                return _result(0), False
            for c in local:
                repo.main.append(c)
                self.log.append({"t": t, "what": "revert", "repo": repo.name, "item": c.item, "sha": c.reverts, "new": c.sha,
                                 "bad": repo.main[repo.index(c.reverts or "")].bad})
            tree.update(head=local[-1].sha, local=[])
            return _result(0), True
        return _result(0), False

    def release(self, repo: Repo, sha: str, t: float, by: Any) -> bool:
        """The site switches to `sha`.  Returns whether this repeated a release that had already succeeded."""
        last = repo.releases[-1]
        again = repo.live == sha and last.ok and not repo.unsettled
        repo.live = sha
        ok = repo.healthy
        repo.unsettled = not ok
        repo.releases.append(Release(t, sha, ok, by))
        self.log.append({"t": t, "what": "release", "repo": repo.name, "sha": sha, "ok": ok, "by": by, "again": again})
        return again

    def probe(self, repo: Repo, url: str) -> tuple[int | None, bytes]:
        if url.endswith("/denied"):
            return 403, b"{}"
        body = json.dumps({"version": repo.live, "release": repo.live, "commit": repo.live}).encode()
        return (200, body) if repo.healthy else (HEALTH_DOWN, body)
