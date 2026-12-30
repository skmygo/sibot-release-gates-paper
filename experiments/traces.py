"""Records what one simulation does as a list of model events (lean/Gate/Model.lean) for the conformance check.

The dispatcher's part is read off the database after every committed transaction, the outside part off the fake GitHub
and the fake site.  Nothing is read from the program's own opinion of what it did.

    python experiments/traces.py --src PATH --out FILE [--random 200] [--seed 0]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import sut as sut_mod  # noqa: E402
from sim import Sim  # noqa: E402
from sut import HOOK, loads, rows  # noqa: E402

ALONE_S = 60.0         # two rounds of the program's own periodic pass, which adopts items that nobody is working on
OPEN = {"queued": "queued", "claimed": "held", "running": "held", "lost_contact": "away"}


class Traced(Sim):
    def __init__(self, *a: Any, **kw: Any) -> None:
        self.events: list[str] = []
        self.db_runs: dict[int, tuple[str, int]] = {}
        self.stage: dict[int, str] = {}
        self.unread: dict[int, bool] = {}
        self.ops: dict[int, int] = {}                        # machine -> run whose release routine is under way
        self.looked: set[int] = set()
        self.alone: dict[int, float] = {}                    # item -> since when nobody is responsible for it
        self.reverts = 0
        self.home = 0
        super().__init__(*a, **kw)
        HOOK.after = self.committed

    def emit(self, *words: Any) -> None:
        self.events.append(" ".join(str(int(w)) if isinstance(w, bool) else str(w) for w in words))

    def number(self, machine_id: str | None) -> int:
        return next((i for i, m in enumerate(self.machines, 1) if m.id == machine_id), 0)

    # ------------------------------------------------------------------ the dispatcher
    def committed(self) -> None:
        items = {r["id"]: r for r in rows("SELECT id, state FROM work_items ORDER BY id")}
        runs = {r["id"]: r for r in rows("SELECT id, item_id, state, machine_id, handled_at FROM runs WHERE item_id IS NOT NULL ORDER BY id")}
        asks = {r["item_id"] for r in rows("SELECT item_id FROM ledger WHERE type = 'ask' AND state = 'open'")}
        for i in items:
            if i not in self.stage:
                self.emit("item", i)
                self.stage[i] = "waiting"
        fresh, moves = [], []
        for r, row in runs.items():
            new = (OPEN.get(row["state"], "over"), self.number(row["machine_id"]))
            old = self.db_runs.get(r)
            self.db_runs[r] = new
            if old is None:
                fresh.append((r, row, new))
            elif old[0] != new[0] or (new[0] == "held" and old[1] != new[1]):
                moves.append((new[0] != "over", r, row, old, new))
        for _, r, row, old, new in sorted(moves, key=lambda x: (x[0], x[1])):
            if new[0] == "over":
                self.emit("finish", r, row["state"] in ("succeeded", "failed"))
                self.unread[row["item_id"]] = True
            elif old[0] == "over":
                self.emit("revive", r, new[1])
                self.stage[row["item_id"]], self.unread[row["item_id"]] = "busy", False
            elif new[0] == "held":
                self.emit(*(("claim", r, new[1]) if old[0] == "queued" else ("back", r)))
            elif new[0] == "away":
                self.emit("lose", r)
            else:
                self.emit("unclaim", r)
        for r, row, new in fresh:
            i = row["item_id"]
            self.emit(*(("start", r, i) if self.stage[i] == "waiting" and not self.unread.get(i) else ("settle", i, "run", r)))
            self.stage[i], self.unread[i] = "busy", False
            if new[0] == "over":                             # created and closed in one transaction
                self.emit("finish", r, row["state"] in ("succeeded", "failed"))
                self.unread[i] = True
            elif new[0] == "held":
                self.emit("claim", r, new[1])
        live = {row["item_id"] for row in runs.values() if row["state"] in OPEN}
        left = {row["item_id"] for row in runs.values() if row["state"] not in OPEN and row["handled_at"] is None}
        for i, item in items.items():
            if i in live:
                self.alone.pop(i, None)
                continue
            state = item["state"]
            want = "done" if state in ("done", "cancelled") else "busy" if i in left else "ask" if i in asks else \
                "wait" if state in ("planned", "queued") else "abandon"
            if want == "abandon":                            # the model hears of it when somebody takes over, or when nobody did
                if self.clock.t - self.alone.setdefault(i, self.clock.t) < ALONE_S:
                    continue
            else:
                self.alone.pop(i, None)
            now = {"wait": "waiting", "ask": "asking", "done": "final"}.get(want, want)
            if want == "busy" or (self.stage[i] == now and not self.unread.get(i)):
                continue
            self.emit(*(("abandon", i) if want == "abandon" else ("settle", i, want)))
            self.stage[i], self.unread[i] = now, False

    def run(self) -> dict[str, Any]:
        out = super().run()
        for i, since in self.alone.items():
            if self.clock.t - since >= ALONE_S and self.stage[i] != "abandon":
                self.emit("abandon", i)
        return out

    # ------------------------------------------------------------------ the workers and the outside world
    def commit_of(self, payload: dict[str, Any]) -> int:
        spec = payload.get("spec") or {}
        if payload["op"] == "merge_pr":
            pr = self.world.find_pr(self.repo, str(spec.get("pr") or ""))
            return self.repo.index(pr.merge_sha) if pr and pr.merge_sha else -1
        return self.repo.index(str((spec.get("rollback") or {}).get("sha") or "?"))

    def drive(self, mach: Any, local: Any, reply: Any) -> None:
        super().drive(mach, local, reply)
        op, run = local.op, local.payload["id"]
        if op is None or op.dead or op.request is None or run in self.looked or self.repo.how == "none":
            return
        what, arg = op.request
        script = self.repo.how != "push"
        if what == "probe" or (what == "shell" and arg[0] == "DEPLOY"):
            m, k = self.machines.index(mach) + 1, self.commit_of(local.payload)
            if k < 0:
                return
            self.looked.add(run)
            if script:
                self.home = self.home or m
                self.emit("look", m, run, k, self.repo.healthy and k <= self.repo.index(self.repo.live) and what == "probe")
            else:
                self.emit("watch", m, run, k)
            self.ops[m] = run

    def note(self, what: str, **kw: Any) -> None:
        super().note(what, **kw)
        m = next((i for i, x in enumerate(self.machines, 1) if x.name == kw.get("machine")), 0) if hasattr(self, "machines") else 0
        if what == "merge":
            self.emit("merge", kw["pr"])
        elif what == "release":
            h, ok = self.repo.index(self.repo.live), self.repo.healthy
            if kw.get("platform"):
                self.emit("rebuilt", h, ok)
            elif self.ops.get(m) == kw["run"]:
                self.emit("release", m, kw["run"], h, ok)
            else:
                self.emit("late", h, ok)
        elif what == "fault" and kw["kind"] == "shell: error" and m in self.ops:
            self.emit("failed", m, self.ops[m])
        elif what == "op_done" and self.ops.get(m) == kw["run"]:
            self.emit("free", m, kw["run"])
            del self.ops[m]

    def pushed(self) -> None:
        done = [e for e in self.world.log if e["what"] == "revert"]
        for e in done[self.reverts:]:
            m = next((i for i, x in enumerate(self.machines, 1) for r in x.runs.values()
                      if r.op is not None and r.op.tree.get("head") == self.repo.head), 0)
            self.emit("revert", m, self.ops.get(m, 0))
        self.reverts = len(done)
        super().pushed()

    def worker_dies(self, mach: Any) -> None:
        if mach.up:
            m = self.machines.index(mach) + 1
            self.emit("die", m)
            self.ops.pop(m, None)
        super().worker_dies(mach)

    def text(self, name: str) -> str:
        """Header: name, home, platform, checks, pinned, contained, truthful."""
        checks = self.repo.how == "script" and bool((self.sut.deploy_config[self.sc.how].get("expect") or {}).get("json_path"))
        # pinned = 0: the simulated repositories name no release machine; contained = 0: a command outlives its worker
        head = ("trace", name, self.home, self.repo.how == "push", checks, False, False, True)
        return "\n".join([" ".join(str(int(w)) if isinstance(w, bool) else str(w) for w in head), *self.events]) + "\n"


def install(sut: Any) -> None:
    """Calls HOOK.after when a transaction that changed something was committed (also when the server dies right after)."""
    real = sut_mod._run

    async def run(self: Any, fn: Any) -> Any:
        before, crashed = HOOK.writes, None
        try:
            return await real(self, fn)
        except sut_mod.Crash as exc:
            crashed = exc
            raise
        finally:
            if HOOK.writes != before and getattr(HOOK, "after", None) is not None and not (crashed and HOOK.conn.in_transaction):
                HOOK.after()

    sut.db_mod.Database._run = run


__all__ = ["Traced", "install", "loads"]


def record(sut: Any, seeds: range, singles: int = 0) -> str:
    """Every fixed scenario without a fault, a fixed sample of the single-fault runs, then random runs."""
    import random

    from scenarios import BASE, draw
    from sim import EXT_FAULTS, RPC_FAULTS, WRITE_FAULTS, Planned, Random

    install(sut)
    out, plans = [], []

    def one(name: str, sim: Traced) -> dict[str, Any]:
        got = sim.run()
        out.append(sim.text(name))
        return got

    for sc in BASE:
        size = one(sc.name, Traced(sut, sc))
        plans += [(sc, ("write", k), w) for k in range(1, size["writes"] + 1) for w in WRITE_FAULTS]
        plans += [(sc, ("rpc", k), w) for k in range(1, size["rpcs"] + 1) for w in RPC_FAULTS]
        plans += [(sc, ("ext", k), w) for k in range(1, size["exts"] + 1) for w in EXT_FAULTS]
    random.Random("traces").shuffle(plans)
    for sc, where, kind in plans[:singles]:
        one(f"{sc.name}:{where[0]}:{where[1]}:{kind}", Traced(sut, sc, faults=Planned({where: kind})))
    for seed in seeds:
        rng = random.Random(f"faults:{seed}")
        limit = rng.randint(0, 4)
        one(f"seed-{seed}", Traced(sut, draw(seed), seed, Random(rng, limit, rng.choice((0.004, 0.01, 0.03))), mix=rng.choice((0.0, 0.05, 0.3))))
    HOOK.after = None
    return "".join(out)


def main() -> None:
    from sim import load

    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--random", type=int, default=200)
    ap.add_argument("--singles", type=int, default=0)
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()
    Path(a.out).write_text(record(load(a.src), range(a.seed, a.seed + a.random), a.singles), encoding="utf-8")


if __name__ == "__main__":
    main()
