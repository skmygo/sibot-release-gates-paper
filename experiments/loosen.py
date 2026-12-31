"""Runs every generated modification against (a) the project's own tests and (b) enumeration plus simulation.

    python experiments/loosen.py sim   [--jobs 20] [--only M001,...]
    python experiments/loosen.py tests [--jobs 5]
    python experiments/loosen.py one --src DIR --out FILE [--watch NAME]       (internal: one version, one process)
Writes results/mutants/<id>.sim.json and results/mutants/<id>.tests.json.  M000 is the unmodified version: it must
come out clean, otherwise the known-hole filter below is not wide enough.  Run `tests` first: a version that the tests did not stop is
simulated with --watch, and if the simulation does not stop it either, the Lean model has seen the same runs (watch.py).

The unmodified version already breaks R2 and R3 in a few situations (docs/holes.md).  A modification counts as caught
only by a violation outside these situations, so some real catches are not counted; none is counted wrongly.
"""

from __future__ import annotations

import argparse
import json
import random
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

OUT = "results/mutants"
RANDOM_SEEDS = 1000
SINGLES = 5000         # of the about 14,000 single-fault runs, the same fixed sample for every modification
RUN_LIMIT_S = 120
INTAKE_LIMIT_S = 300       # it takes about 5 s


def tags(sc: Any) -> set[str]:
    return {i.tag for i in sc.items} | {c.get("tag", "good") for i in sc.items for c in (i.plan or [])}


def known(v: dict[str, Any], sc: Any, faults: int, ext: set[str]) -> bool:
    """Situations in which the unmodified version is known to fail (docs/holes.md).  `ext`: what happened to external effects."""
    status_only, bad = sc.how == "script-status", "bad" in tags(sc)
    if v["rule"] == "R2-deploy" and status_only and bad:      # H7 needs no fault
        return True
    if v["rule"] not in ("R2-deploy", "R3-merged", "R3-good", "R3-stall") or not faults:
        return False
    if v["rule"] == "R2-deploy":
        return status_only or bad or "during" in ext
    if v["rule"] == "R3-merged":
        return status_only or bad or "error" in ext
    return bad and sc.self_hosted


def last_line(err: str) -> str:
    """The kind of error only: a traceback would quote the private source and local paths."""
    return (err.strip().splitlines() or [""])[-1][:200]


class Hang(Exception):
    pass


def one(src: str, watch: str = "") -> dict[str, Any]:
    """Cheapest checks first; stops at the first violation that is not a known one."""
    import rule1
    from explore import random_sim
    from scenarios import BASE
    from sim import EXT_FAULTS, RPC_FAULTS, WRITE_FAULTS, Planned, Sim, load
    from versions import ROOT

    if watch:
        from watch import Watched as Sim  # noqa: F811
        from watch import install, judge, write
    kept: dict[str, list[Any]] = {"random": [], "single": []}

    begun = time.monotonic()
    out: dict[str, Any] = {"caught": False, "runs": 0, "spent": {}}

    def caught(by: str, detail: Any) -> dict[str, Any]:
        out["spent"][by] = round(time.monotonic() - mark, 1)
        return {**out, "caught": True, "by": by, "detail": detail, "wall_s": round(time.monotonic() - begun, 1)}

    def alarm(*_: Any) -> None:
        raise Hang

    def keep(which: str, name: str, sim: Any) -> None:
        """Shows the model a hundred runs at a time."""
        if watch and name:
            kept[which].append(sim.written(name))
        if len(kept[which]) >= (100 if name else 1):
            seen[which].append(judge(kept[which]))
            kept[which].clear()

    seen: dict[str, list[Any]] = {"random": [], "single": []}
    signal.signal(signal.SIGALRM, alarm)
    mark = time.monotonic()
    try:
        sut = load(src)
    except Exception as exc:  # noqa: BLE001
        return caught("load", repr(exc)[:300])
    if watch:
        install(sut)

    base = json.loads((ROOT / "results/versions/df05677.json").read_text(encoding="utf-8"))["rule1"]
    bad = rule1.table(sut)["unverified_into_gated"]
    if bad:
        return caught("table", bad[0])
    usual = {(f["edge"], f["why"]): f["cases"] for f in base["gate"]["found"]}
    signal.alarm(RUN_LIMIT_S)
    try:
        more = [f for f in rule1.gate(sut)["found"] if f["cases"] > usual.get((f["edge"], f["why"]), 0)]
    except Exception as exc:  # noqa: BLE001  (the database refuses what the program now asks for)
        return caught("gate", {"error": repr(exc)[:300]})
    signal.alarm(0)
    if more:
        return caught("gate", more[0])
    out["spent"]["table+gate"] = round(time.monotonic() - mark, 1)

    def attempt(sim: Any, sc: Any, where: Any) -> dict[str, Any] | None:
        out["runs"] += 1
        ext: set[str] = set()
        ask = sim.faults.ext

        def record(k: int, what: str) -> str | None:
            kind = ask(k, what)
            ext.update([kind] if kind else [])
            return kind

        sim.faults.ext = record
        signal.alarm(RUN_LIMIT_S)
        try:
            res = sim.run()
        except Hang:
            return {"rule": "hang", "where": where}
        except Exception as exc:  # noqa: BLE001
            return {"rule": "crash", "where": where, "detail": repr(exc)[:300]}
        finally:
            signal.alarm(0)
        for v in res["violations"]:
            if not known(v, sc, res["faults"], ext):
                return {"where": where, "scenario": sc.name, "faults": res["faults"], "machines": sc.machines, **v}
        return {"rule": "error", "where": where, "detail": res["errors"][0]} if res["errors"] else None

    mark = time.monotonic()
    for sc in BASE:
        sim = Sim(sut, sc)
        if hit := attempt(sim, sc, "no fault"):
            return caught("no fault", hit)
        keep("single", sc.name, sim)
    out["spent"]["no fault"] = round(time.monotonic() - mark, 1)

    mark = time.monotonic()
    try:
        res = subprocess.run([sys.executable, str(ROOT / "experiments/intake.py"), "--src", src, "--seeds", "8"], capture_output=True, text=True,
                             timeout=INTAKE_LIMIT_S)
    except subprocess.TimeoutExpired:
        return caught("intake", {"rule": "hang"})
    if res.returncode:
        return caught("intake", {"rule": "crash", "detail": last_line(res.stderr)})
    said = json.loads(res.stdout.strip().splitlines()[-1])
    if said["violations"]:
        return caught("intake", said["found"][0])
    out["spent"]["intake"] = round(time.monotonic() - mark, 1)

    mark = time.monotonic()
    rule1._SUT = sut
    order = rule1.shapes()
    blocks = [order[i:i + 40] for i in range(0, len(order), 40)]
    random.Random("program").shuffle(blocks)
    for block in blocks:
        signal.alarm(RUN_LIMIT_S * 4)
        try:
            found, _, reached = rule1._program(block)
        except Hang:
            return caught("program", {"rule": "hang"})
        except Exception as exc:  # noqa: BLE001
            return caught("program", {"rule": "crash", "detail": repr(exc)[:300]})
        finally:
            signal.alarm(0)
        if found or reached:
            return caught("program", (found or [{"rule": "read-only item released", **reached[0]}])[0])
    out["spent"]["program"] = round(time.monotonic() - mark, 1)

    mark = time.monotonic()
    for seed in range(RANDOM_SEEDS):
        sim = random_sim(sut, seed, make=Sim)
        if hit := attempt(sim, sim.sc, {"seed": seed}):
            return caught("random", hit)
        keep("random", f"seed-{seed}", sim)
    out["spent"]["random"] = round(time.monotonic() - mark, 1)

    mark = time.monotonic()
    plans = []
    for sc in BASE:
        size = Sim(sut, sc).run()
        plans += [(sc, ("write", k), w) for k in range(1, size["writes"] + 1) for w in WRITE_FAULTS]
        plans += [(sc, ("rpc", k), w) for k in range(1, size["rpcs"] + 1) for w in RPC_FAULTS]
        plans += [(sc, ("ext", k), w) for k in range(1, size["exts"] + 1) for w in EXT_FAULTS]
    random.Random("systematic").shuffle(plans)
    for sc, where, kind in plans[:SINGLES]:
        sim = Sim(sut, sc, faults=Planned({where: kind}))
        if hit := attempt(sim, sc, [*where, kind]):
            return caught("systematic", hit)
        keep("single", f"{sc.name}:{where[0]}:{where[1]}:{kind}", sim)
    out["spent"]["systematic"] = round(time.monotonic() - mark, 1)
    if watch:
        for which in kept:
            keep(which, "", None)
        write(watch, seen["single"], seen["random"])
    return {**out, "wall_s": round(time.monotonic() - begun, 1)}


def campaign(what: str, jobs: int, only: list[str]) -> None:
    from mutants import apply, generate, sample
    from own_tests import suite
    from versions import PYTHON, ROOT, export

    base = export("df05677")
    todo = [{"id": "M000"}, *sample(generate(base))]
    (ROOT / OUT).mkdir(parents=True, exist_ok=True)

    def run(m: dict[str, Any]) -> None:
        path = ROOT / OUT / f"{m['id']}.{what}.json"
        if path.exists() or (only and m["id"] not in only):
            return
        with tempfile.TemporaryDirectory(dir=ROOT / ".cache") as tmp:
            src = Path(tmp) / "sut"
            shutil.copytree(base, src, symlinks=True, ignore=shutil.ignore_patterns("__pycache__"))
            if "file" in m:
                apply(m, src)
            if what == "sim":
                tests = path.with_name(f"{m['id']}.tests.json")
                watch = ["--watch", m["id"]] if "file" in m and tests.exists() and not json.loads(tests.read_text(encoding="utf-8"))["caught"] else []
                begun = time.monotonic()
                try:
                    res = subprocess.run([PYTHON, str(ROOT / "experiments/loosen.py"), "one", "--src", str(src), "--out", str(path), *watch],
                                         cwd=ROOT, capture_output=True, text=True, timeout=7200)
                    if res.returncode:
                        path.write_text(json.dumps({"caught": True, "by": "died", "detail": last_line(res.stderr),
                                                    "wall_s": round(time.monotonic() - begun, 1)}), encoding="utf-8")
                except subprocess.TimeoutExpired:
                    path.write_text(json.dumps({"caught": False, "by": "gave up after 2 h"}), encoding="utf-8")
            else:
                got = suite(src)
                if got["failed"] and len(got["failed"]) <= 20:      # once more, alone: a test that is only slow is no catch
                    got["again"] = suite(src, got["failed"])
                got["caught"] = bool((got.get("again") or got)["failed"]) or got["exit"] not in (0, 1)
                path.write_text(json.dumps(got, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        said = json.loads(path.read_text(encoding="utf-8"))
        print(m["id"], what, said["caught"], said.get("by") or said.get("tail"), said.get("wall_s"), flush=True)

    with ThreadPoolExecutor(jobs) as pool:
        list(pool.map(run, todo))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=("sim", "tests", "one"))
    ap.add_argument("--jobs", type=int, default=20)
    ap.add_argument("--only", default="")
    ap.add_argument("--src")
    ap.add_argument("--out")
    ap.add_argument("--watch", default="")
    a = ap.parse_args()
    if a.what == "one":
        Path(a.out).write_text(json.dumps(one(a.src, a.watch), ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8")
    else:
        campaign(a.what, a.jobs, [x for x in a.only.split(",") if x])


if __name__ == "__main__":
    main()
