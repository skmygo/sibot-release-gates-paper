"""Load one version of the system under test (SUT) and expose the seams the simulator needs.

The SUT is the real Python code: manager, fleet service, scheduler, store, SQLite schema and the
worker's merge / deploy routines.  Only the outside world is replaced (clock, GitHub, git, production
site, network).  One process loads exactly one version.
"""

from __future__ import annotations

import asyncio
import importlib
import importlib.util
import inspect
import json
import logging
import sqlite3
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

START = datetime(2026, 12, 20, 2, 0, tzinfo=UTC)


class Crash(BaseException):
    """The server process dies here (never caught by `except Exception`)."""


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> datetime:
        return START + timedelta(seconds=self.t)


class Hook:
    """What the current simulation wants to know about every database transaction."""

    def __init__(self) -> None:
        self.clock = Clock()
        self.conn: sqlite3.Connection | None = None
        self.on_write: Any = None      # (index) -> None | "before" | "after"
        self.writes = 0
        self.gate: Any = None          # async callable; a scheduling point in front of every transaction


HOOK = Hook()


def _iso_now() -> str:
    return HOOK.clock().isoformat(timespec="milliseconds").replace("+00:00", "Z")


async def _run(self: Any, fn: Any) -> Any:
    """Database._run with the same contract (commit on success, roll back on error), a scheduling point
    before it, and a crash point before and after every commit that changed something."""
    if HOOK.gate is not None:
        await HOOK.gate()
    else:
        await asyncio.sleep(0)
    conn = HOOK.conn
    before = conn.total_changes
    try:
        out = fn(conn)
    except BaseException:
        conn.rollback()
        raise
    if conn.total_changes == before:
        conn.commit()
        return out
    HOOK.writes += 1
    where = HOOK.on_write(HOOK.writes) if HOOK.on_write is not None else None
    if where == "before":
        conn.rollback()
        raise Crash
    conn.commit()
    if where == "after":
        raise Crash
    return out


async def _nothing(*_: Any, **__: Any) -> None:
    return None


class SUT:
    def __init__(self, src: Path, core_only: bool = False) -> None:
        """core_only: just the tables, the transition table and the store (versions before the manager existed)."""
        self.src = Path(src).resolve()
        logging.disable(logging.CRITICAL)
        sys.path.insert(0, str(self.src))
        self.db_mod = importlib.import_module("app.storage.db")
        self.events = importlib.import_module("app.notify.events")
        self.model = importlib.import_module("app.work.model")
        self.machine = importlib.import_module("app.work.machine")
        self.store = importlib.import_module("app.work.store")
        self._template: sqlite3.Connection | None = None
        self.db_mod.Database._run = _run
        if core_only:
            return
        self.inbox = importlib.import_module("app.notify.inbox")
        self.manager = importlib.import_module("app.work.manager")
        self.policy = importlib.import_module("app.work.policy")
        self.service = importlib.import_module("app.fleet.service")
        for name in ("app.work.upkeep", "app.work.care"):      # self-started maintenance: out of scope, and it would call PyPI
            try:
                mod = importlib.import_module(name)
            except ImportError:
                continue
            mod.run = _nothing
        if hasattr(self.manager.Manager, "brief"):              # the morning digest card
            self.manager.Manager.brief = _nothing
        for name, mod in list(sys.modules.items()):             # rows are stamped with now_iso(): follow the simulated clock
            if name.startswith("app.") and getattr(mod, "now_iso", None) is not None:
                mod.now_iso = _iso_now
        spec = importlib.util.spec_from_file_location("sut_worker", self.src / "worker" / "sibot_worker.py")
        assert spec is not None and spec.loader is not None
        self.worker = importlib.util.module_from_spec(spec)
        sys.modules["sut_worker"] = self.worker
        spec.loader.exec_module(self.worker)
        self.has_logins = "logins" in inspect.signature(self.manager.build).parameters
        self.deploy_config = self._deploy_config()

    def _deploy_config(self) -> dict[str, dict[str, Any]]:
        """How repositories are released, taken from this version's own configuration file when it has one."""
        path = self.src / "app" / "prompting" / "repos.yaml"
        repos: dict[str, Any] = {}
        if path.exists():
            import yaml

            repos = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("repos") or {}
        def first(how: str, *, names_version: bool | None = None) -> dict[str, Any]:
            """The first repository released this way; `names_version`: its health answer says which version is running."""
            for repo in repos.values():
                cfg = (repo or {}).get("deploy") or {}
                named = bool((cfg.get("expect") or {}).get("json_path"))
                if cfg.get("how") == how and names_version in (None, named):
                    return dict(cfg)
            return {"how": how, "health_url": "http://prod/health"}

        push, script, status_only = first("push"), first("script", names_version=True), first("script", names_version=False)
        for cfg in (push, script, status_only):
            cfg["health_url"] = "http://prod/health"
            cfg.pop("machine", None)
            cfg.pop("headers", None)
            if cfg.get("denied_url"):
                cfg["denied_url"] = "http://prod/denied"
            if cfg["how"] == "script":
                cfg["cmd"] = "DEPLOY"
        return {"push": push, "script": script, "script-status": status_only, "none": {}}

    # ------------------------------------------------------------------ a fresh, empty database per simulation
    def new_db(self, loop: asyncio.AbstractEventLoop) -> Any:
        if HOOK.conn is not None:
            HOOK.conn.close()
        conn = sqlite3.connect(":memory:", check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        HOOK.conn = conn
        HOOK.writes, HOOK.on_write, HOOK.gate = 0, None, None
        db = self.db_mod.Database(Path("/nonexistent/sim.db"))
        if self._template is None:
            db_path, db.path = db.path, Path("/tmp/sim.db")     # init() makes the parent folder
            loop.run_until_complete(db.init())
            db.path = db_path
            self._template = sqlite3.connect(":memory:", check_same_thread=False)
            conn.backup(self._template)
        else:
            self._template.backup(conn)
        HOOK.writes = 0
        return db

    def build(self, db: Any) -> Any:
        """What the server does at start-up: every in-memory object is new, only the database survives."""
        events = self.events.Events(db)
        inbox = self.inbox.Inbox(db, events)
        args = [db, events, inbox, None]
        if self.has_logins:
            args.append(importlib.import_module("app.workers.claude_login").LoginRelay())
        manager = self.manager.build(*args, script_dir=self.src / "worker", clock=HOOK.clock)
        manager.fleet.boot_at = HOOK.clock()
        return manager


def auth() -> dict[str, Any]:
    expires = (START + timedelta(days=20)).isoformat().replace("+00:00", "Z")
    return {"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "firstParty", "loginExpiresAt": expires}


def rows(sql: str, args: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    """Read the SUT's tables from outside (never through its own code)."""
    assert HOOK.conn is not None
    return [dict(r) for r in HOOK.conn.execute(sql, args)]


def loads(text: Any, default: Any) -> Any:
    try:
        return json.loads(text) if isinstance(text, str) and text else default
    except ValueError:
        return default


__all__ = ["HOOK", "SUT", "START", "Clock", "Crash", "SimpleNamespace", "auth", "loads", "rows"]
