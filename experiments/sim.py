"""Discrete-event simulation of the dispatcher: the real server code and the real worker release routines,
driven by simulated machines, participants, faults and time.

What is real: app/work, app/fleet, app/notify, the SQLite schema and transactions, and the worker's
`run_op` (merge, release, health check, rollback).
What is modelled: the worker's polling / heartbeat / outbox loop, the language-model sessions (they return
canned reports), GitHub, git, and the production site.  See docs/simulation.md for the gap.
"""

from __future__ import annotations

import asyncio
import heapq
import random
from dataclasses import dataclass, field
from typing import Any

from sut import HOOK, SUT, Clock, Crash, auth, loads, rows
from world import OpThread, Repo, World, patch_worker

TICK_S, SWEEP_S, POLL_S, BEAT_S, RETRY_S = 30.0, 30.0, 10.0, 10.0, 15.0
SERVER_RESTART_S, WORKER_RESTART_S, CONFIRM_S = 20.0, 20.0, 25.0
HORIZON_S = 12 * 3600.0           # a run that is still moving after this long is reported as such
IDLE_S = 3 * 3600.0               # nothing in the database moved for this long: it will not move again
MAX_STEPS, MAX_RUNS = 12000, 80   # a work item that keeps spinning is judged where it is
NEGATIVE = ("hold", "drop", "cancel", "close", "no", "stop", "keep")


class Lost(Exception):
    """The caller sees a network error: the request or its response did not arrive, or the server is down."""


@dataclass
class ItemSpec:
    kind: str = "change"
    tag: str = "good"              # good | bad (breaks the site, passes verification) | flawed (fails verification once)
    repo: str | None = "demo"
    delivery: str | None = None
    plan: list[dict[str, Any]] | None = None
    needs: dict[str, Any] | None = None
    at: float = 0.0


@dataclass
class Scenario:
    name: str
    how: str = "push"
    items: list[ItemSpec] = field(default_factory=list)
    machines: int = 2
    slots: int = 1
    self_hosted: bool = False
    build_s: float = 60.0
    cooperative: bool = True       # nobody refuses, asks, or reports failure on their own
    noise: float = 0.0             # chance that a participant behaves in one of the other documented ways


class NoFaults:
    limit = 0
    count = 0

    def write(self, k: int) -> str | None:
        return None

    def rpc(self, k: int, what: str) -> str | None:
        return None

    def ext(self, k: int, what: str) -> str | None:
        return None


class Planned(NoFaults):
    """Inject exactly the given faults: {("write", 17): "after", ("rpc", 4): "resp", ("ext", 2): "before"}."""

    def __init__(self, plan: dict[tuple[str, int], str]) -> None:
        self.plan, self.count, self.limit = plan, 0, len(plan)

    def _hit(self, kind: str, k: int) -> str | None:
        out = self.plan.get((kind, k))
        self.count += out is not None
        return out

    def write(self, k: int) -> str | None:
        return self._hit("write", k)

    def rpc(self, k: int, what: str) -> str | None:
        return self._hit("rpc", k)

    def ext(self, k: int, what: str) -> str | None:
        return self._hit("ext", k)


WRITE_FAULTS = ("before", "after")
RPC_FAULTS = ("req", "resp", "die", "cut")          # request lost, response lost, worker dies after it, network cut
EXT_FAULTS = ("before", "during", "after", "error") # worker dies before / during / after an external effect; the effect fails


class Random(NoFaults):
    def __init__(self, rng: random.Random, limit: int, rate: float) -> None:
        self.rng, self.limit, self.rate, self.count = rng, limit, rate, 0

    def _draw(self, rate: float, kinds: tuple[str, ...]) -> str | None:
        if self.count >= self.limit or self.rng.random() >= rate:
            return None
        self.count += 1
        return self.rng.choice(kinds)

    def write(self, k: int) -> str | None:
        return self._draw(self.rate, WRITE_FAULTS)

    def rpc(self, k: int, what: str) -> str | None:
        return self._draw(self.rate, RPC_FAULTS)

    def ext(self, k: int, what: str) -> str | None:
        return self._draw(min(self.rate * 20, 0.5), EXT_FAULTS)


@dataclass
class Local:
    """One run as the worker sees it."""
    payload: dict[str, Any]
    op: OpThread | None = None
    beating: bool = True
    ready: dict[str, Any] | None = None      # the finished session's report, not yet put in the outbox
    epoch: int = 0


class Machine:
    def __init__(self, index: int, slots: int) -> None:
        self.name, self.slots = f"m{index + 1}", slots
        self.id = ""
        self.up, self.net_until = True, -1.0
        self.runs: dict[int, Local] = {}
        self.outbox: dict[int, dict[str, Any]] = {}
        self.locks: dict[str, Any] = {}
        self.epoch = 0


class Sim:
    def __init__(self, sut: SUT, sc: Scenario, seed: int = 0, faults: NoFaults | None = None, *, trace: bool = False,
                 mix: float = 0.0) -> None:
        self.sut, self.sc, self.seed = sut, sc, seed
        self.rng = random.Random(f"{sc.name}:{seed}")
        self.faults = faults or NoFaults()
        self.mix = mix                       # chance that another request overlaps with this one
        self.clock = HOOK.clock = Clock()
        self.world = World(f"{sc.name}:{seed}")
        self.repo: Repo = self.world.add_repo("demo", "script" if sc.how.startswith("script") else sc.how,
                                              build_s=sc.build_s, self_hosted=sc.self_hosted)
        self.loop = asyncio.new_event_loop()
        self.heap: list[tuple[float, int, Any]] = []
        self.seq = 0
        self.n_rpc = self.n_ext = 0
        self.server_up = True
        self.violations: list[dict[str, Any]] = []
        self.verified: dict[int, list[tuple[int, str]]] = {}   # item -> [(verifier run, head it looked at)]
        self.answers: dict[int, list[dict[str, Any]]] = {}      # item -> what the user said to open questions
        self.closed_by_user: set[int] = set()
        self.owner_runs: dict[int, int] = {}                    # item -> last owner run that handed something in
        self.states: dict[int, str] = {}
        self.seen_states: set[str] = set()
        self.tags: dict[str, str] = {}
        self.broken: set[int] = set()                            # items whose first (bad / flawed) attempt is spent
        self.moved = 0.0
        self.failed_release = False                              # a release command itself failed: rolling back is right
        self.last_fault = 0.0
        self.trace: list[dict[str, Any]] | None = [] if trace else None
        self.abstract: set[Any] = set()
        self.db = sut.new_db(self.loop)
        HOOK.on_write = None
        self.m = sut.build(self.db)
        self.machines = [Machine(i, sc.slots) for i in range(sc.machines)]
        self.errors: list[str] = []

    # ------------------------------------------------------------------ plumbing
    def at(self, delay: float, fn: Any) -> None:
        self.seq += 1
        heapq.heappush(self.heap, (self.clock.t + max(delay, 0.0), self.seq, fn))

    def jitter(self, base: float) -> float:
        return base * (0.8 + 0.4 * self.rng.random())

    def note(self, what: str, **kw: Any) -> None:
        if self.trace is not None:
            self.trace.append({"t": round(self.clock.t, 2), "what": what, **kw})

    def violate(self, rule: str, **detail: Any) -> None:
        key = (rule, detail.get("item"))
        if all((v["rule"], v.get("item")) != key for v in self.violations):
            self.violations.append({"rule": rule, "t": round(self.clock.t, 1), **detail})
        self.note("violation", rule=rule, **detail)

    def _on_write(self, k: int) -> str | None:
        out = self.faults.write(k)
        if out:
            self.last_fault = self.clock.t
            self.note("fault", kind=f"server dies {out} write {k}")
        return out

    def srv(self, *makes: Any) -> list[Any]:
        """Run one request (or several overlapping ones) inside the server.  A crash kills all of them."""
        if not self.server_up:
            raise Lost
        HOOK.gate = self._gate if len(makes) > 1 else None

        async def together() -> list[Any]:
            return await asyncio.gather(*(mk() for mk in makes), return_exceptions=True)

        try:
            if len(makes) == 1:
                out = [self.loop.run_until_complete(makes[0]())]
            else:
                out = self.loop.run_until_complete(together())
                if any(isinstance(x, Crash) for x in out):
                    raise Crash
        except Crash:
            self.server_dies()
            raise Lost from None
        except Exception as exc:  # noqa: BLE001 - an HTTP error for the caller
            out = [exc]
        finally:
            HOOK.gate = None
        self.observe()
        return out

    async def _gate(self) -> None:
        for _ in range(self.rng.randrange(4)):
            await asyncio.sleep(0)

    def server_dies(self) -> None:
        self.server_up = False
        self.observe()
        self.at(SERVER_RESTART_S, self.server_starts)

    def server_starts(self) -> None:
        if self.server_up:
            return
        if self.repo.self_hosted and not self.repo.healthy:      # the broken release is the dispatcher itself
            return self.at(SERVER_RESTART_S, self.server_starts)
        self.m = self.sut.build(self.db)
        self.server_up = True
        self.note("server_start")

    def rpc(self, mach: Machine, what: str, make: Any) -> Any:
        """One worker request over the network, with everything that can go wrong with it."""
        if not self.server_up or self.clock.t < mach.net_until:
            raise Lost
        self.n_rpc += 1
        fault = self.faults.rpc(self.n_rpc, what)
        if fault:
            self.last_fault = self.clock.t
            self.note("fault", kind=f"{what}: {fault}", machine=mach.name)
        if fault == "cut":
            mach.net_until = self.clock.t + self.rng.choice((45.0, 200.0, 1200.0))
            self.last_fault = mach.net_until
            raise Lost
        if fault == "req":
            raise Lost
        partner = self.partner(mach) if self.mix and self.rng.random() < self.mix else None
        if partner is None:
            out = self.srv(make)[0]
        else:
            out, other = self.srv(make, partner[0])
            if partner[1] is not None:
                partner[1](other)
        if fault == "die":
            self.worker_dies(mach)
            raise Lost
        if fault == "resp":
            raise Lost
        if isinstance(out, Exception):
            raise out
        return out

    def partner(self, mach: Machine) -> tuple[Any, Any] | None:
        """Another request that is being served at the same time."""
        others = [m for m in self.machines if m is not mach and m.up and self.clock.t >= m.net_until and self.free(m) > 0]
        pick = self.rng.randrange(3)
        if pick == 0 and others:
            other = self.rng.choice(others)
            return (lambda: self.m.fleet.next(other.id, self.free(other), sorted(other.runs), 0)), \
                (lambda out: self.received(other, out) if isinstance(out, dict) else None)
        return ((lambda: self.m.tick()), None) if pick == 1 else ((lambda: self.m.fleet.sweep()), None)

    # ------------------------------------------------------------------ set up
    def start(self) -> None:
        async def machines() -> None:
            for mach in self.machines:
                if hasattr(self.m.fleet, "create_machine"):
                    created, _ = await self.m.fleet.create_machine(mach.name)
                else:
                    created, _ = await self.db.create_worker(mach.name)
                mach.id = created["id"]
                await self.m.fleet.hello(created, self.hello_body(mach))
                if self.sc.how != "absent":
                    await self.m.registry.apply_inventory(mach.id, {"scanned": ["repos"], "repos": [
                        {"path": "/srv/work/demo", "remote_url": "https://github.com/example/demo.git", "branch": "main"}]})
            import json

            cfg = json.dumps(self.sut.deploy_config[self.sc.how])
            await self.db._run(lambda c: c.execute("UPDATE repos SET deploy = ?, owner = 'sk'", (cfg,)))
            if any(r["name"] == "verify_recipe" for r in rows("PRAGMA table_info(repos)")):
                await self.db._run(lambda c: c.execute("UPDATE repos SET verify_recipe = 'VERIFY.md'"))

        self.loop.run_until_complete(machines())
        HOOK.writes, HOOK.on_write = 0, self._on_write
        for i, spec in enumerate(self.sc.items):
            self.at(spec.at, lambda i=i, spec=spec: self.request(i, spec))
        self.at(self.jitter(TICK_S), self.tick)
        self.at(self.jitter(SWEEP_S), self.sweep)
        for mach in self.machines:
            self.at(self.rng.random() * POLL_S, lambda mach=mach: self.poll(mach, mach.epoch))
        if not self.sc.cooperative:
            self.at(60.0, self.user)

    def hello_body(self, mach: Machine) -> dict[str, Any]:
        return {"version": getattr(self.sut.worker, "VERSION", "2.0"), "script_sha": self.m.fleet.script()[1], "slots": mach.slots,
                "auth": auth(), "running": [{"run_id": i} for i, r in mach.runs.items()
                                              if r.op is None and r.ready is None and i not in mach.outbox]}

    def request(self, i: int, spec: ItemSpec) -> None:
        """The user asks for something.  If the server dies before saying yes, the user looks and asks again."""
        title = f"item{i}-{spec.tag}"
        self.tags[title] = spec.tag
        if rows("SELECT 1 FROM work_items WHERE title = ?", (title,)):
            return
        kw: dict[str, Any] = {"scope": {"repo": spec.repo} if spec.repo and spec.kind != "ask" else {}}
        if spec.delivery:
            kw["delivery"] = {"mode": spec.delivery}
        if spec.needs:
            kw["needs"] = dict(spec.needs)
        if spec.kind != "plan":
            kw["done_checks"] = [{"id": "c1", "type": "cmd", "cmd": "make check", "expect": "exit 0"}]
        try:
            out = self.srv(lambda: self.m.create_item(self.sut.model.ItemSpec(kind=spec.kind, title=title, goal="do it", **kw)))[0]
            if isinstance(out, Exception):
                self.errors.append(f"create_item: {out!r}")
        except Lost:
            self.at(60.0, lambda: self.request(i, spec))

    # ------------------------------------------------------------------ the server's own timers
    def tick(self) -> None:
        if self.server_up:
            try:
                self.srv(lambda: self.m.tick())
            except Lost:
                pass
        self.at(self.jitter(TICK_S if self.clock.t - self.moved < 1800 else 300.0), self.tick)

    def sweep(self) -> None:
        if self.server_up:
            try:
                self.srv(lambda: self.m.fleet.sweep())
            except Lost:
                pass
        self.at(self.jitter(SWEEP_S if self.clock.t - self.moved < 1800 else 300.0), self.sweep)

    # ------------------------------------------------------------------ the worker's loop (modelled)
    def free(self, mach: Machine) -> int:
        return max(mach.slots - len(mach.runs), 0)

    def poll(self, mach: Machine, epoch: int) -> None:
        if epoch != mach.epoch or not mach.up:
            return
        if self.free(mach) > 0:
            try:
                out = self.rpc(mach, "next", lambda: self.m.fleet.next(mach.id, self.free(mach), sorted(mach.runs), 0))
                if isinstance(out, dict):
                    self.received(mach, out)
            except Lost:
                pass
            except Exception as exc:  # noqa: BLE001
                self.errors.append(f"next: {exc!r}")
        if mach.epoch == epoch:
            self.at(self.jitter(POLL_S if self.clock.t - self.moved < 1800 else 120.0), lambda: self.poll(mach, epoch))

    def received(self, mach: Machine, out: dict[str, Any]) -> None:
        for run_id in out.get("drop") or []:
            self.stop_local(mach, run_id, "superseded")
        payload = out.get("run")
        if payload and payload["id"] not in mach.runs:       # RunLoop: a run it still holds is not started again
            self.note("claim", machine=mach.name, run=payload["id"], role=payload["op"] or payload["role"], item=payload["item_id"])
            self.begin(mach, payload)

    def begin(self, mach: Machine, payload: dict[str, Any]) -> None:
        local = mach.runs[payload["id"]] = Local(payload)
        self.beat(mach, local, mach.epoch)
        if not mach.up:                               # died before the session was launched: nothing is running for it
            local.ready = {"report": None}
            return
        if payload["id"] not in mach.runs:
            return
        if payload["op"]:
            local.op = OpThread(self, mach, payload)
            self.at(0.5, lambda: self.drive(mach, local, None))
        else:
            seconds = self.rng.uniform(25, 90) if payload["role"] != "verifier" else self.rng.uniform(15, 50)
            self.at(seconds, lambda: self.session_ends(mach, local))

    def beat(self, mach: Machine, local: Local, epoch: int) -> None:
        run_id = local.payload["id"]
        if mach.epoch != epoch or mach.runs.get(run_id) is not local or not mach.up or run_id in mach.outbox:
            return
        effects = {"transcript_bytes": int(self.clock.t * 10)} if local.op is None and not local.payload["op"] else {}
        try:
            out = self.rpc(mach, "beat", lambda: self.m.fleet.beat(mach.id, run_id, {"session_id": f"s{run_id}", "effects": effects}))
            if out.get("command") == "stop":
                self.stop_local(mach, run_id, str(out.get("reason") or "cancel"))
        except Lost:
            pass
        except Exception as exc:  # noqa: BLE001
            if hasattr(exc, "status_code"):
                if exc.status_code == 404 and not local.payload["op"]:
                    self.stop_local(mach, run_id, "superseded")
            else:
                self.errors.append(f"beat: {exc!r}")
        if mach.epoch == epoch and mach.runs.get(run_id) is local and local.beating:
            self.at(self.jitter(BEAT_S), lambda: self.beat(mach, local, epoch))

    def stop_local(self, mach: Machine, run_id: int, reason: str) -> None:
        local = mach.runs.get(run_id)
        if local is None or run_id in mach.outbox:
            return
        self.note("stop", machine=mach.name, run=run_id, reason=reason)
        if local.op is not None:
            local.op.rd.stop.set()                    # the op notices at its own waiting points
            return
        if reason == "superseded":
            del mach.runs[run_id]
        else:
            ended = {"cancel": "cancel", "pause": "paused", "stuck": "stuck", "preempt": "preempt", "budget": "budget"}.get(reason, "stuck")
            self.hand_in(mach, run_id, {"report": None, "ended": ended, "effects": {}})

    def session_ends(self, mach: Machine, local: Local) -> None:
        run_id = local.payload["id"]
        if mach.runs.get(run_id) is not local:
            return
        body = self.participant(mach, local.payload)
        if not mach.up:                               # the session outlives the worker process; its report file waits
            local.ready = body
            return
        self.hand_in(mach, run_id, body)

    def hand_in(self, mach: Machine, run_id: int, body: dict[str, Any]) -> None:
        mach.outbox[run_id] = body
        self.deliver(mach, run_id, mach.epoch)

    def deliver(self, mach: Machine, run_id: int, epoch: int) -> None:
        body = mach.outbox.get(run_id)
        if body is None or mach.epoch != epoch or not mach.up:
            return
        try:
            self.rpc(mach, "report", lambda: self.m.fleet.report(mach.id, run_id, dict(body)))
        except Lost:
            self.at(self.jitter(RETRY_S), lambda: self.deliver(mach, run_id, epoch))
            return
        except Exception as exc:  # noqa: BLE001 - 4xx: the worker gives up; 5xx: it keeps trying
            if not hasattr(exc, "status_code"):
                self.errors.append(f"report: {exc!r}")
                self.at(60.0, lambda: self.deliver(mach, run_id, epoch))
                return
        mach.outbox.pop(run_id, None)
        mach.runs.pop(run_id, None)                          # the slot is free only once the report is delivered
        self.note("report", machine=mach.name, run=run_id, ended=body.get("ended"))

    def worker_dies(self, mach: Machine) -> None:
        """The worker process is killed.  Its model sessions keep running; its op threads do not."""
        if not mach.up:
            return
        mach.up = False
        mach.epoch += 1
        mach.locks = {}
        self.last_fault = self.clock.t
        for local in mach.runs.values():
            if local.op is not None:
                local.op.kill()
        self.at(self.rng.choice((WORKER_RESTART_S, WORKER_RESTART_S, 120.0, 1200.0)), lambda: self.worker_starts(mach))

    def worker_starts(self, mach: Machine) -> None:
        """Worker.connect(): say hello with the sessions that are still alive, then settle what was cut off."""
        try:
            out = self.rpc(mach, "hello", lambda: self.m.fleet.hello({"id": mach.id, "name": mach.name}, self.hello_body(mach)))
        except Lost:
            return self.at(self.jitter(RETRY_S), lambda: self.worker_starts(mach))
        mach.up = True
        self.last_fault = max(self.last_fault, self.clock.t)
        self.note("worker_start", machine=mach.name)
        for run_id in out.get("drop") or []:
            mach.runs.pop(run_id, None)
        for run_id in list(mach.outbox):                     # settle_dead: resent on the side, not held as running
            mach.runs.pop(run_id, None)
            self.deliver(mach, run_id, mach.epoch)
        for run_id, local in list(mach.runs.items()):
            if local.op is not None or local.payload["op"]:
                del mach.runs[run_id]
                self.hand_in(mach, run_id, {"result": {"error": "worker restarted, op was cut off"}, "ended": "error"})
            elif local.ready is not None:
                del mach.runs[run_id]
                self.hand_in(mach, run_id, {**local.ready, "ended": "gone" if local.ready.get("report") else "restart"})
            else:
                self.beat(mach, local, mach.epoch)
        self.at(1.0, lambda epoch=mach.epoch: self.poll(mach, epoch))

    # ------------------------------------------------------------------ driving the real worker routines
    def drive(self, mach: Machine, local: Local, reply: Any) -> None:
        op = local.op
        assert op is not None
        run_id = local.payload["id"]
        if mach.runs.get(run_id) is not local or op.dead or not mach.up:
            return
        ask = op.step(reply)
        if ask is None:
            op.thread.join(5)
            ended, result = op.done or ("error", {"error": "no result"})
            self.note("op_done", machine=mach.name, run=run_id, op=local.payload["op"], result=result)
            return self.hand_in(mach, run_id, {"result": result, "ended": ended})
        what, arg = ask
        again = lambda value, delay=0.2: self.at(delay, lambda: self.drive(mach, local, value))  # noqa: E731
        if what == "sleep":
            return again(None, arg)
        if what == "chat":
            return again(self.server_up and self.repo.healthy, 1.0)
        if what == "gh":
            return again(self.world.view(self.repo, arg[2]) if arg[:2] == ["pr", "view"] else {}, 1.0)
        if what == "probe":
            return again(self.world.probe(self.repo, arg), 0.3)
        if what == "git" and "push" not in arg[:6]:
            return again(self.world.git(self.repo, op.tree, arg, self.clock.t)[0], 0.1)
        if what == "shell" and arg[0] != "DEPLOY":          # a completion check: true to the change under test
            return again((0, False, "ok", 1.0), 2.0)
        return self.effect(mach, local, what, arg, again)

    def effect(self, mach: Machine, local: Local, what: str, arg: Any, again: Any) -> None:
        """An action that changes the outside world: merge, push, release."""
        self.n_ext += 1
        fault = self.faults.ext(self.n_ext, what)
        if fault:
            self.last_fault = self.clock.t
            self.note("fault", kind=f"{what}: {fault}", machine=mach.name)
        by = {"run": local.payload["id"], "item": local.payload["item_id"], "machine": mach.name}
        op = local.op
        assert op is not None

        def act() -> Any:
            if what == "merge":
                out, new = self.world.merge(self.repo, arg, self.clock.t)
                if new:
                    self.merged(self.world.log[-1])
                return out
            if what == "git":
                out, new = self.world.git(self.repo, op.tree, arg, self.clock.t)
                if new:
                    self.pushed()
                return out
            self.released(op.tree.get("head", self.repo.head), by)
            return 0, False, "released", 5.0

        seconds = self.rng.uniform(5, 40) if what == "shell" else 1.5
        if fault == "error":
            if what == "shell":
                self.repo.unsettled = self.failed_release = True
                return again((1, False, "deploy script failed", 5.0), seconds)
            from world import _result

            return again(_result(1, err="network error"), seconds)
        if fault == "before":
            return self.worker_dies(mach)
        if fault == "during" and what == "shell":           # the command runs in its own session and outlives the worker
            self.at(seconds, act)
            return self.worker_dies(mach)
        if fault in ("during", "after"):
            act()
            return self.worker_dies(mach)

        def finish() -> None:
            if mach.up and mach.runs.get(local.payload["id"]) is local and not op.dead:
                self.drive(mach, local, act())
            elif what == "shell":
                act()

        self.at(seconds, finish)

    def pushed(self) -> None:
        """main moved: a push-to-release site builds the newest commit, one build at a time."""
        repo = self.repo
        if repo.how != "push":
            return
        if repo.building:
            repo.pending = True
            return
        repo.building = True
        target = repo.head
        self.at(repo.build_s, lambda: self.built(target))

    def built(self, target: str) -> None:
        repo = self.repo
        repo.building = False
        self.released(target, {"platform": True})
        if repo.pending:
            repo.pending = False
            self.pushed()

    def released(self, sha: str, by: dict[str, Any]) -> None:
        again = self.world.release(self.repo, sha, self.clock.t, by)
        self.note("release", sha=sha[:8], again=again, **by)
        if again:
            self.violate("R2-deploy", item=by.get("item"), sha=sha[:8], run=by.get("run"))
        if self.repo.self_hosted:                            # the dispatcher is what was released: it restarts
            self.server_dies_quietly()

    def server_dies_quietly(self) -> None:
        if self.server_up:
            self.server_up = False
            self.at(SERVER_RESTART_S, self.server_starts)

    def merged(self, entry: dict[str, Any]) -> None:
        item, head = entry["item"], entry["head"]
        self.note("merge", item=item, pr=entry["pr"], sha=entry["sha"][:8])
        if not self.allowed(item, head):
            self.violate("R1-merge", item=item, head=head[:8])
        self.pushed()

    # ------------------------------------------------------------------ participants
    def participant(self, mach: Machine, payload: dict[str, Any]) -> dict[str, Any]:
        """What a model session hands in.  Reads its assignment the way a person reads a ticket."""
        item = rows("SELECT * FROM work_items WHERE id = ?", (payload["item_id"],))[0]
        role = payload["role"]
        out = {"owner": self.owner, "verifier": self.verifier, "planner": self.planner}[role](mach, payload, item)
        out.setdefault("ended", "done")
        out.setdefault("session_id", f"s{payload['id']}")
        if self.sc.noise and out["ended"] == "done" and self.rng.random() < 0.15:
            out["ended"] = self.rng.choice(("gone", "blocked"))   # the session looked idle or was gone, its report is there
        return out

    def noisy(self) -> bool:
        return self.sc.noise > 0 and self.rng.random() < self.sc.noise

    def tag(self, item: dict[str, Any]) -> str:
        return str(item["title"]).rsplit("-", 1)[-1]

    def owner(self, mach: Machine, payload: dict[str, Any], item: dict[str, Any]) -> dict[str, Any]:
        kind, repo = item["kind"], self.repo
        report: dict[str, Any] = {"v": 2, "outcome": "done", "summary": "done as asked", "after_deploy": [],
                                  "done_checks": [{"id": "g1", "type": "look", "what": "result", "expect": "as asked"}]}
        effects: dict[str, Any] = {"transcript_bytes": int(self.clock.t * 10) + 1}
        self.owner_runs[item["id"]] = payload["id"]
        if not self.sc.cooperative and self.noisy():
            how = self.rng.choice(("partial", "needs_input", "blocked", "failed", "no_report"))
            if how == "no_report":
                return {"report": None, "ended": "no_report", "effects": effects}
            report["outcome"] = how
            if how == "needs_input":
                report["asks"] = [{"kind": self.rng.choice(("irreversible", "publish", "access", "product")), "question": "which one?",
                                   "options": [{"key": "a", "label": "first"}, {"key": "b", "label": "second"}], "pick": "a",
                                   "evidence": "", "risk": ""}]
            if how != "failed":
                return {"report": report, "effects": effects}
        mode = loads(item["delivery"], {}).get("mode", "none")
        if kind == "ask" or mode == "none" or item["repo_id"] is None or (payload.get("workdir") or {}).get("mode") == "scratch":
            return {"report": report, "effects": effects}
        first = item["id"] not in self.broken
        bad = self.tag(item) == "bad" and first
        self.broken.add(item["id"])
        mine = [p for p in repo.prs.values() if p.item == item["id"]]
        if mine and mine[-1].state == "OPEN":
            pr = mine[-1]                                    # keep working on the open pull request
            pr.head, pr.bad, pr.conflict = self.world.sha(), bad, False
        else:
            pr = self.world.open_pr(repo, item["id"], bad)
        if not self.sc.cooperative and self.noisy():
            pr.conflict = True
        # A later attempt also puts right what this item broke before; with the site down, whatever is broken.
        broken = repo.bad_at(repo.head)
        own = {c.sha for c in repo.main if c.item == item["id"]}
        pr.repairs = () if bad else tuple(x for x in broken if x in own or not repo.healthy)
        branch = str((payload.get("workdir") or {}).get("branch") or f"work/{item['id']}")
        shape = self.rng.random() if self.sc.noise else 0.0  # the report format shows `"pr": null`: a link or a number
        ref: Any = f"https://github.com/example/{repo.name}/pull/{pr.number}" if shape < 0.7 else pr.number if shape < 0.85 else str(pr.number)
        report["changes"] = {"branch": branch, "base": repo.head, "head": pr.head, "pr": ref, "files": ["src/a.py"],
                             "deployed": False, "noop": False}
        if mode == "commit":
            report["changes"]["pr"] = None
        effects.update(commits=1, head=pr.head, base=repo.head, branch=branch, pushed=True, files=["src/a.py"])
        return {"report": report, "effects": effects}

    def verifier(self, mach: Machine, payload: dict[str, Any], item: dict[str, Any]) -> dict[str, Any]:
        head = str((payload.get("workdir") or {}).get("head") or "")
        if head.startswith("origin/") or not head:
            head = str(item["head_sha"] or "")
        report: dict[str, Any] = {"v": 2, "outcome": "done", "summary": "checked", "verdict": "PASS", "after_deploy": [],
                                  "checks": [{"id": "c1", "ran": True, "pass": True, "evidence": "exit 0"}]}
        fails = self.tag(item) == "flawed" and ("f", item["id"]) not in self.broken
        self.broken.add(("f", item["id"]))  # type: ignore[arg-type]
        if fails:
            report.update(verdict="FAIL", findings=[{"severity": "blocker", "what": "wrong result", "evidence": "x", "repro": "y"}])
        elif not self.sc.cooperative and self.noisy():
            shape = self.rng.choice(("notes", "fail", "no_verdict", "blocked", "partial_pass", "unran_pass", "failed_pass"))
            if shape == "notes":
                report["verdict"] = "PASS_NOTES"
            elif shape == "fail":
                report.update(verdict="FAIL", findings=[{"severity": "blocker", "what": "wrong result", "evidence": "x", "repro": "y"}])
            elif shape == "no_verdict":
                return {"report": None, "ended": "no_report", "effects": {}}
            elif shape == "blocked":
                report.update(outcome="blocked", verdict=None)
            elif shape == "partial_pass":
                report["outcome"] = "partial"
            else:
                report["checks"][0].update({"ran": shape == "failed_pass", "pass": False})
        valid = report["outcome"] == "done" and report["verdict"] in ("PASS", "PASS_NOTES") \
            and all(c["ran"] and c["pass"] for c in report["checks"])
        if valid:
            self.verified.setdefault(item["id"], []).append((payload["id"], head))
        return {"report": report, "effects": {"transcript_bytes": int(self.clock.t * 10) + 1}}

    def planner(self, mach: Machine, payload: dict[str, Any], item: dict[str, Any]) -> dict[str, Any]:
        spec = next((s for i, s in enumerate(self.sc.items) if item["title"] == f"item{i}-{s.tag}"), None)
        items = []
        for n, child in enumerate((spec.plan if spec else None) or [{"key": "a"}]):
            one = {"key": child["key"], "kind": child.get("kind", "change"), "title": f"part{n}-{child.get('tag', 'good')}",
                   "goal": "one part", "deps": child.get("deps", []), "scope": {"repo": "demo", "paths": [f"src/{child['key']}.py"]},
                   "needs": child.get("needs", {}),
                   "done_checks": [{"id": "c1", "type": "cmd", "cmd": "make check", "expect": "exit 0"}]}
            if one["kind"] == "ask":
                one["scope"] = {}
            if child.get("delivery"):
                one["delivery"] = {"mode": child["delivery"]}
            items.append(one)
        return {"report": {"v": 2, "outcome": "done", "summary": "split", "plan": {"items": items}}, "effects": {}}

    # ------------------------------------------------------------------ the user
    def user(self) -> None:
        """Answers open questions: picks an option, or only types something.  Sometimes the tap arrives twice."""
        if self.server_up:
            for ask in rows("SELECT * FROM ledger WHERE type = 'ask' AND state = 'open' ORDER BY id"):
                if self.rng.random() < 0.5:
                    continue
                options = [o.get("key") for o in loads(ask["options"], []) if isinstance(o, dict)]
                typed = self.rng.random() < 0.35 or not options
                choice = None if typed else self.rng.choice(options)
                text = "not yet, I want to look at it first" if typed else None
                calls = [lambda a=ask, c=choice, t=text: self.m.answer(a["id"], c, t)] * (2 if self.rng.random() < 0.3 else 1)
                self.answers.setdefault(ask["item_id"], []).append({"kind": ask["kind"], "choice": choice, "t": self.clock.t})
                try:
                    out = self.srv(*calls)
                except Lost:
                    continue
                self.note("answer", item=ask["item_id"], kind=ask["kind"], choice=choice)
                if len(calls) == 2 and not any(isinstance(x, Exception) for x in out):
                    self.violate("R2-answer", item=ask["item_id"], ledger=ask["id"])
                if choice in ("close", "drop"):
                    self.closed_by_user.add(ask["item_id"])
        if self.clock.t < HORIZON_S / 4:
            self.at(self.jitter(60.0), self.user)

    # ------------------------------------------------------------------ oracles
    def allowed(self, item: int, head: str | None = None) -> bool:
        """Released by a valid verification of this very work, or by the user explicitly choosing to go on."""
        said = [a for a in self.answers.get(item, []) if a["choice"] is not None and a["choice"] not in NEGATIVE]
        if said:
            return True
        passes = self.verified.get(item, [])
        if head is not None:
            return any(h == head for _, h in passes)
        return any(run > self.owner_runs.get(item, 0) for run, _ in passes)

    def observe(self) -> None:
        """After every request: did a work item enter a gated state without permission?  Did anything move?"""
        for r in rows("SELECT id, state, kind, root_id FROM work_items"):
            old = self.states.get(r["id"])
            if old == r["state"]:
                continue
            self.states[r["id"]] = r["state"]
            self.seen_states.add(r["state"])
            self.moved = self.clock.t
            self.note("item", item=r["id"], old=old, new=r["state"])
            if r["state"] in ("done", "shipping") and r["kind"] in ("change", "ops") and old not in ("done", "shipping") \
                    and r["id"] not in self.closed_by_user and not self.allowed(r["id"]):
                self.violate("R1-state", item=r["id"], state=r["state"], old=old)
        n = rows("SELECT (SELECT COUNT(*) FROM runs) + (SELECT COUNT(*) FROM trail) + (SELECT COUNT(*) FROM runs WHERE state = 'running') AS n")[0]["n"]
        if n != getattr(self, "_n", None):
            self._n = n
            self.moved = self.clock.t
        self.snapshot()

    def snapshot(self) -> None:
        """Abstract state for the saturation measure of criteria/lean-criterion.md."""
        by_item: dict[int, list[str]] = {}
        for r in rows("SELECT item_id, COALESCE(op, role) AS role, state FROM runs"):
            by_item.setdefault(r["item_id"], []).append(f"{r['role']}:{r['state']}")
        holding = {i for m in self.machines for i in m.runs}
        dead = {r["item_id"] for r in rows("SELECT id, item_id FROM runs WHERE state IN ('succeeded','failed','interrupted','cancelled')")
                if r["id"] in holding} if holding else set()
        for item, state in self.states.items():
            merges = [e for e in self.world.log if e["what"] == "merge" and e["item"] == item]
            shipped = sum(1 for e in self.world.log if e["what"] == "release" and merges
                          and self.repo.contains(merges[-1]["sha"], e["sha"]) and e["t"] >= merges[-1]["t"])
            self.abstract.add((state, tuple(sorted(by_item.get(item, []))), bool(merges), min(shipped, 2), item in dead))

    def settled(self) -> bool:
        if self.clock.t < self.last_fault + CONFIRM_S or any(s.at > self.clock.t for s in self.sc.items) or not self.server_up:
            return False
        if any(m.runs or m.outbox or not m.up for m in self.machines) or self.repo.building:
            return False
        if len(self.states) < len(self.sc.items):
            return False
        waiting = {r["item_id"] for r in rows("SELECT item_id FROM ledger WHERE type = 'ask' AND state = 'open'")}
        if not self.sc.cooperative and waiting and self.clock.t < HORIZON_S / 4:
            return False
        if rows("SELECT 1 FROM runs WHERE state IN ('queued', 'claimed', 'running', 'lost_contact') LIMIT 1"):
            return False
        return all(s in ("done", "cancelled") or i in waiting for i, s in self.states.items()) and self.clock.t - self.moved > 200

    def verdict(self) -> None:
        """Faults are over and the system had its time: where did everything end up?"""
        asks = {r["item_id"] for r in rows("SELECT item_id FROM ledger WHERE type = 'ask' AND state = 'open'")}
        cards = rows("SELECT dedupe_key, item_id, level FROM inbox WHERE resolved_at IS NULL")
        items = {r["id"]: r for r in rows("SELECT * FROM work_items")}
        repo, gone = self.repo, self.repo.reverted()
        good = self.sc.cooperative and self.faults.count <= 3
        for item_id, item in items.items():
            root = item["root_id"] or item_id
            told = any(c["item_id"] in (item_id, root) or c["dedupe_key"] in (f"summary:{root}", f"alert:down:{item['repo_id']}")
                       for c in cards)
            state = item["state"]
            merges = [c for c in repo.main if c.kind == "merge" and c.item == item_id]
            mode = loads(item["delivery"], {}).get("mode", "none")
            ships = mode == "deploy" or (repo.how == "push" and mode == "merge")
            if state not in ("done", "cancelled") and item_id not in asks and not self.waits(items, item, asks):
                self.violate("R3-stall", item=item_id, state=state)
            if merges and ships and repo.how != "none" and item_id not in self.closed_by_user:
                kept = [c for c in merges if c.sha not in gone]
                live = bool(kept) and repo.contains(kept[-1].sha, repo.live) and self.worked(kept[-1])
                if not live and (state == "done" or not told):
                    self.violate("R3-merged", item=item_id, state=state, told=told, reverted=not kept)
            if good and state != "done" and not self.others_broke(item_id):
                self.violate("R3-good", item=item_id, state=state)
        if good and not any(c.bad for c in repo.main) and not self.failed_release:
            for e in self.world.log:
                if e["what"] == "revert":
                    self.violate("R3-good", item=e["item"], reverted=True)

    def worked(self, commit: Any) -> bool:
        """The site ran a version with this commit and was healthy (somebody else may have broken it since)."""
        return any(r.ok and self.repo.contains(commit.sha, r.sha) for r in self.repo.releases)

    def others_broke(self, item: int) -> bool:
        """A broken change of another item was merged: failing because of it is not this item's story."""
        return any(c.kind == "merge" and c.bad and c.item != item for c in self.repo.main)

    def waits(self, items: dict[int, dict[str, Any]], item: dict[str, Any], asks: set[int]) -> bool:
        if item["state"] != "planned":
            return False
        return any(d in asks or (d in items and self.waits(items, items[d], asks)) for d in loads(item["deps"], []))

    # ------------------------------------------------------------------ run
    def run(self) -> dict[str, Any]:
        self.start()
        steps = 0
        while self.heap:
            t, _, fn = heapq.heappop(self.heap)
            if t > HORIZON_S or steps > MAX_STEPS:
                break
            self.clock.t = max(self.clock.t, t)
            fn()
            steps += 1
            if steps % 200 == 0 and rows("SELECT 1 FROM runs GROUP BY item_id HAVING COUNT(*) > ?", (MAX_RUNS,)):
                break
            if steps % 8 == 0 and (self.settled() or self.clock.t - max(self.moved, self.last_fault) > IDLE_S):
                break
        self.verdict()
        for mach in self.machines:
            for local in mach.runs.values():
                if local.op is not None:
                    local.op.kill()
        HOOK.on_write = HOOK.gate = None
        out = {"scenario": self.sc.name, "seed": self.seed, "violations": self.violations, "t": round(self.clock.t), "steps": steps,
               "writes": HOOK.writes, "rpcs": self.n_rpc, "exts": self.n_ext, "faults": self.faults.count,
               "items": {str(k): v for k, v in sorted(self.states.items())}, "errors": self.errors[:5]}
        self.loop.close()
        return out


def load(src: Any) -> SUT:
    sut = SUT(src)
    patch_worker(sut.worker)
    return sut
