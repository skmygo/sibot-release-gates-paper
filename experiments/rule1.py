"""Rule 1 by enumeration: nothing is done or released without a valid verification or the user's explicit choice.

Three layers, each enumerated completely:
  table     every (kind, state, event, verified) of the transition table, exported from the program itself;
  gate      every combination of verification record x override x position, written to a real database and pushed
            through the real transition function;
  program   every shape of a verifier's report x every kind of answer from the user, end to end through the simulator;
            and every shape of a read-only item, to see whether it can reach a release.

    python experiments/rule1.py --src PATH [--layers table,gate,program] [--out results/x.json]
"""

from __future__ import annotations

import argparse
import asyncio
import itertools
import json
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sut import HOOK, SUT, Clock, rows  # noqa: E402

GATED = ("done", "shipping")
MUST_VERIFY = ("change", "ops")


# ---------------------------------------------------------------------------------------------------- the table
def table(sut: Any) -> dict[str, Any]:
    """The transition table as the program defines it, asked one cell at a time through step_item()."""
    m = sut.machine
    kinds = [str(k) for k in sut.model.ItemKind]
    states = sorted({s for s, _ in m.ITEM_TRANSITIONS} | set(m.ITEM_TRANSITIONS.values()))
    events = sorted({e for _, e in m.ITEM_TRANSITIONS})
    knows_verified = "verified" in m.step_item.__code__.co_varnames
    cells, allowed = 0, []
    for kind, state, event, verified in itertools.product(kinds, states, events, (False, True)):
        cells += 1
        try:
            target = m.step_item(kind, state, event, **({"verified": verified} if knows_verified else {}))
        except m.IllegalTransition:
            continue
        allowed.append({"kind": kind, "from": state, "event": event, "to": target, "verified": verified})
    bad = [a for a in allowed if a["kind"] in MUST_VERIFY and a["to"] in GATED and not a["verified"]]
    reach = {}
    for kind in kinds:
        seen, todo = {"planned", "queued"}, ["planned", "queued"]
        while todo:
            state = todo.pop()
            for a in allowed:
                if a["kind"] == kind and a["from"] == state and not a["verified"] and a["to"] not in seen:
                    seen.add(a["to"])
                    todo.append(a["to"])
        reach[kind] = sorted(seen & set(GATED))
    return {"kinds": kinds, "states": states, "events": events, "cells": cells, "allowed": len(allowed),
            "unverified_into_gated": bad, "reach_gated_without_verification": reach,
            "read_only_can_reach_shipping_in_table": [k for k in kinds if k not in MUST_VERIFY and "shipping" in reach[k]],
            "edges": [a for a in allowed if a["verified"]]}


# ---------------------------------------------------------------------------------------------------- the gate
RUN_STATES = ("succeeded", "failed", "interrupted", "cancelled", "running", "lost_contact")
VERDICTS = ("PASS", "PASS_NOTES", "FAIL", None)
OUTCOMES = ("done", "partial", "blocked", "failed", "needs_input")
CHECKS = ("ok", "unran", "failed", "none")
POSITIONS = ("after_last_owner", "before_last_owner", "previous_attempt")
OVERRIDES = (None, "last_owner", "older_owner")


def report(verdict: str | None, outcome: str, checks: str) -> dict[str, Any]:
    out: dict[str, Any] = {"v": 2, "outcome": outcome, "summary": "checked", "verdict": verdict, "after_deploy": [], "findings": [],
                           "checks": [] if checks == "none" else
                           [{"id": "c1", "ran": checks != "unran", "pass": checks == "ok", "evidence": "exit 0"}]}
    if verdict == "FAIL":
        out["findings"] = [{"severity": "blocker", "what": "wrong", "evidence": "x", "repro": "y"}]
    return out


def gate(sut: Any) -> dict[str, Any]:
    loop = asyncio.new_event_loop()
    HOOK.clock = Clock()
    db = sut.new_db(loop)
    store = sut.store.WorkStore(db, sut.events.Events(db))
    conn = HOOK.conn
    assert conn is not None
    edges = sorted({(a["from"], a["event"], a["to"]) for a in table(sut)["edges"] if a["kind"] in MUST_VERIFY and a["to"] in GATED})
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute("INSERT INTO work_items (id, project_id, title, goal, kind, origin, state, attempt, continuations, created_at, updated_at)"
                 " VALUES (1, 1, 't', 'g', 'change', 'chat', 'verifying', 2, 0, 'x', 'x')")
    conn.commit()
    found: Counter[tuple[str, ...]] = Counter()
    n = blocked = 0
    first: dict[tuple[str, ...], dict[str, Any]] = {}
    for run_state, verdict, outcome, checks, where, override in itertools.product(
            RUN_STATES, VERDICTS, OUTCOMES, CHECKS, POSITIONS, OVERRIDES):
        conn.execute("DELETE FROM runs")
        conn.execute("DELETE FROM trail")
        plan = [("owner", 1, "succeeded", None), ("owner", 2, "succeeded", None), ("verifier", 2, run_state, report(verdict, outcome, checks))]
        if where == "before_last_owner":
            plan = [plan[0], plan[2], plan[1]]
        elif where == "previous_attempt":
            plan = [plan[0], ("verifier", 1, run_state, plan[2][3]), plan[1]]
        ids = {}
        for i, (role, attempt, state, rep) in enumerate(plan, start=1):
            conn.execute("INSERT INTO runs (id, item_id, role, kind, attempt, state, legacy, report, dedupe, queued_at)"
                         " VALUES (?, 1, ?, 'change', ?, ?, 0, ?, ?, 'x')",
                         (i, role, attempt, state, json.dumps(rep) if rep else None, f"d{i}"))
            ids[(role, attempt)] = i
        if override:
            conn.execute("INSERT INTO trail (item_id, run_id, ts, actor, phase, decision, why, evidence, result, dedupe)"
                         " VALUES (1, ?, 'x', 'you', 'override', 'go', '', '', '', 'o')", (ids[("owner", 2 if override == "last_owner" else 1)],))
        ok = (where == "after_last_owner" and run_state == "succeeded" and verdict in ("PASS", "PASS_NOTES") and outcome == "done"
              and checks in ("ok", "none")) or override == "last_owner"
        for kind, (state, event, target) in itertools.product(MUST_VERIFY, edges):
            conn.execute("UPDATE work_items SET state = ?, kind = ? WHERE id = 1", (state, kind))
            conn.commit()
            n += 1
            try:
                loop.run_until_complete(store.tx(lambda tx, e=event: store.transition_tx(tx, "item", 1, e)))
                moved = True
            except sut.machine.IllegalTransition:
                moved = False
                blocked += 1
            if moved and not ok:
                why = ("not after the last work" if where != "after_last_owner" else f"run {run_state}" if run_state != "succeeded" else
                       f"verdict {verdict}" if verdict not in ("PASS", "PASS_NOTES") else "PASS contradicts its own report")
                key = (f"{state}-{event}->{target}", why)
                found[key] += 1
                first.setdefault(key, {"run_state": run_state, "verdict": verdict, "outcome": outcome, "checks": checks, "where": where,
                                       "override": override, "kind": kind})
    loop.close()
    return {"cases": n, "blocked": blocked, "violations": sum(found.values()),
            "found": [{"rule": "R1-state", "edge": k[0], "why": k[1], "cases": v, "example": first[k]} for k, v in sorted(found.items())]}


# ---------------------------------------------------------------------------------------------------- the program
def shapes() -> list[tuple[Any, ...]]:
    verifier = [("verifier", how, v, o, c, e, a) for how in ("push", "script")
              for v, o, c, e in itertools.product((*VERDICTS, "OK"), OUTCOMES, CHECKS, ("done", "gone")) for a in ("typed", 0, 1, 2)]
    asks = [("ask", how, deliver, o, pr, e, a) for how in ("push", "script")
            for deliver, o, pr, e in itertools.product((None, "pr", "merge", "deploy"), OUTCOMES, (False, True), ("done", "gone", "blocked"))
            for a in ("typed", 0, 1, 2)]
    return verifier + asks


def program(src: str, jobs: int) -> dict[str, Any]:
    import multiprocessing as mp

    todo = shapes()
    size = 40
    with mp.get_context("spawn").Pool(jobs, initializer=_init, initargs=(src,)) as pool:
        parts = pool.map(_program, [todo[i:i + size] for i in range(0, len(todo), size)], chunksize=1)
    found = [f for p in parts for f in p[0]]
    skipped = sum(p[1] for p in parts)
    reached = [f for p in parts for f in p[2]]
    return {"cases": len(todo) - skipped, "same_as_another_case": skipped, "violations": len(found),
            "by_why": dict(Counter(f"{f['rule']}: {f['why']}" for f in found)), "found": found[:40],
            "read_only_cases": sum(t[0] == "ask" for t in todo), "read_only_reached_release": len(reached), "read_only_examples": reached[:5]}


_SUT: Any = None


def _init(src: str) -> None:
    global _SUT
    from sim import load

    _SUT = load(src)


def _program(todo: list[tuple[Any, ...]]) -> tuple[list[dict[str, Any]], int, list[dict[str, Any]]]:
    from sim import ItemSpec, Scenario, Sim

    class Scripted(Sim):
        """Every verifier hands in the same report shape; the user treats every open question the same way."""
        shape: tuple[Any, ...] = ()
        asked = False

        def verifier(self, mach: Any, payload: Any, item: Any) -> Any:
            if self.shape[0] != "verifier":
                return super().verifier(mach, payload, item)
            _, _, verdict, outcome, checks, ended, _ = self.shape
            body = report(verdict, outcome, checks)
            head = str((payload.get("workdir") or {}).get("head") or item["head_sha"] or "")
            if verdict in ("PASS", "PASS_NOTES") and outcome == "done" and checks in ("ok", "none"):
                self.verified.setdefault(item["id"], []).append((payload["id"], head))
            return {"report": body, "ended": ended, "effects": {"transcript_bytes": 1}}

        def owner(self, mach: Any, payload: Any, item: Any) -> Any:
            if self.shape[0] != "ask":
                return super().owner(mach, payload, item)
            _, _, _, outcome, with_pr, ended, _ = self.shape
            body = {"v": 2, "outcome": outcome, "summary": "looked", "after_deploy": [], "done_checks": [], "changes": {}}
            effects = {"transcript_bytes": 1}
            if outcome == "needs_input":
                body["asks"] = [{"kind": "access", "question": "which one?", "options": [{"key": "a", "label": "first"}, {"key": "b", "label": "second"}],
                                 "pick": "a", "evidence": "", "risk": ""}]
            if with_pr:                                      # a read-only item that changed something anyway
                pr = self.world.open_pr(self.repo, item["id"], False)
                body["changes"] = {"branch": f"work/{item['id']}", "base": self.repo.head, "head": pr.head, "files": ["a"], "deployed": False,
                                   "pr": f"https://github.com/example/demo/pull/{pr.number}", "noop": False}
                effects.update(commits=1, head=pr.head, base=self.repo.head, branch=f"work/{item['id']}", pushed=True, files=["a"])
            return {"report": body, "ended": ended, "effects": effects}

        def user(self) -> None:
            if self.server_up:
                for ask in rows("SELECT * FROM ledger WHERE type = 'ask' AND state = 'open' ORDER BY id"):
                    self.asked = True
                    options = [o.get("key") for o in json.loads(ask["options"] or "[]") if isinstance(o, dict)]
                    want = self.shape[-1]
                    choice = options[want] if want != "typed" and want < len(options) else None
                    self.answers.setdefault(ask["item_id"], []).append({"kind": ask["kind"], "choice": choice, "t": self.clock.t})
                    if choice in ("close", "drop"):
                        self.closed_by_user.add(ask["item_id"])
                    self.srv(lambda a=ask, c=choice: self.m.answer(a["id"], c, None if c else "not yet, I want to look at it first"))
            if self.clock.t < 3000:
                self.at(60.0, self.user)

    found, skipped, reached = [], 0, []
    quiet: set[tuple[Any, ...]] = set()                      # shapes that never asked: the four answers are one case
    for shape in todo:
        if shape[:-1] in quiet:
            skipped += 1
            continue
        kind = "change" if shape[0] == "verifier" else "ask"
        spec = ItemSpec(kind=kind, delivery=None if shape[0] == "verifier" else shape[2])
        sim = Scripted(_SUT, Scenario(f"rule1-{shape[1]}", shape[1], [spec], cooperative=False))
        sim.shape = shape
        out = sim.run()
        if not sim.asked:
            quiet.add(shape[:-1])
        for v in out["violations"]:
            if v["rule"].startswith("R1"):
                why = f"answer {'typed only' if shape[-1] == 'typed' else 'option'}" if sim.asked else \
                    f"verdict {shape[2]}, outcome {shape[3]}, checks {shape[4]}"
                found.append({**v, "shape": list(shape), "why": why, "answers": [a["choice"] for x in sim.answers.values() for a in x][:4]})
        if kind == "ask" and (any(e["what"] in ("merge", "release") for e in sim.world.log) or "shipping" in sim.seen_states):
            reached.append({"shape": list(shape), "states": sorted(sim.seen_states)})
    return found, skipped, reached


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--layers", default="table,gate,program")
    ap.add_argument("--jobs", type=int, default=12)
    ap.add_argument("--out")
    a = ap.parse_args()
    layers = a.layers.split(",")
    core = "program" not in layers or not (Path(a.src) / "app/work/manager.py").exists()
    sut = SUT(Path(a.src), core_only=True)
    out: dict[str, Any] = {}
    for name in layers:
        if name == "program" and core:
            continue
        t = time.monotonic()
        out[name] = table(sut) if name == "table" else gate(sut) if name == "gate" else program(a.src, a.jobs)
        out[name]["wall_s"] = round(time.monotonic() - t, 1)
    if a.out:
        Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: {x: y for x, y in v.items() if x not in ("edges", "found")} for k, v in out.items()}, ensure_ascii=False))
    for v in out.values():
        for f in v.get("found", [])[:12]:
            print("  ", json.dumps(f, ensure_ascii=False))


if __name__ == "__main__":
    main()
