"""Run the systematic and the random campaign against one version of the system and write what was found.

    python experiments/explore.py --src PATH --out results/x.json [--random 4000] [--base-only] [--jobs 12]
--watch all|random also shows the Lean model these runs, all of them or only the random ones (watch.py).
"""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import random
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

SUT_: Any = None
WATCH = ""


def _init(src: str, watch: str = "") -> None:
    global SUT_, WATCH
    from sim import load

    SUT_, WATCH = load(src), watch
    if watch:
        from watch import install

        install(SUT_)


def _kind(campaign: str) -> Any:
    """The class of the simulation: one that also writes its events down, if the model is to see this campaign."""
    from sim import Sim

    if WATCH not in ("all", campaign):
        return Sim
    from watch import Watched

    return Watched


def _judged(campaign: str, runs: list[Any]) -> dict[str, Any]:
    if WATCH not in ("all", campaign):
        return {}
    from watch import judge

    return {"watched": judge(runs)}


def _size(index: int) -> tuple[int, int]:
    """How many single-fault runs scenario `index` has."""
    from scenarios import BASE
    from sim import EXT_FAULTS, RPC_FAULTS, WRITE_FAULTS, Sim

    out = Sim(SUT_, BASE[index]).run()
    return index, out["writes"] * len(WRITE_FAULTS) + out["rpcs"] * len(RPC_FAULTS) + out["exts"] * len(EXT_FAULTS)


def _systematic(job: tuple[int, int, int]) -> dict[str, Any]:
    """Scenario `index`: every single-fault run whose number is `part` modulo `parts`."""
    from scenarios import BASE
    from sim import EXT_FAULTS, RPC_FAULTS, WRITE_FAULTS, Planned

    index, part, parts = job
    sc, Sim = BASE[index], _kind("systematic")
    found, abstract, n, kept = [], set(), 0, []
    base = Sim(SUT_, sc)
    size = base.run()
    if part == 0:
        n += 1
        kept += [base.written(sc.name)] if WATCH == "all" else []
        abstract |= base.abstract
        found += [{"fault": None, **v} for v in size["violations"]]
        if size["errors"]:
            found.append({"fault": None, "rule": "error", "detail": size["errors"][0]})
    plans = [(("write", k), w) for k in range(1, size["writes"] + 1) for w in WRITE_FAULTS]
    plans += [(("rpc", k), w) for k in range(1, size["rpcs"] + 1) for w in RPC_FAULTS]
    plans += [(("ext", k), w) for k in range(1, size["exts"] + 1) for w in EXT_FAULTS]
    for i, (where, kind) in enumerate(plans):
        if i % parts != part:
            continue
        sim = Sim(SUT_, sc, faults=Planned({where: kind}))
        out = sim.run()
        n += 1
        abstract |= sim.abstract
        found += [{"fault": [*where, kind], **v} for v in out["violations"]]
        kept += [sim.written(f"{sc.name}:{where[0]}:{where[1]}:{kind}")] if WATCH == "all" else []
    return {"kind": "systematic", "scenario": sc.name, "runs": n, "found": found, "abstract": abstract, **_judged("systematic", kept)}


def random_sim(sut: Any, seed: int, machines: int | None = None, faults: int | None = None, trace: bool = False, make: Any = None) -> Any:
    from scenarios import draw
    from sim import Random, Sim

    rng = random.Random(f"faults:{seed}")
    limit = faults if faults is not None else rng.randint(0, 4)
    return (make or Sim)(sut, draw(seed, machines), seed, Random(rng, limit, rng.choice((0.004, 0.01, 0.03))), trace=trace,
                         mix=rng.choice((0.0, 0.05, 0.3)))


def _random(job: tuple[int, int, int | None, int | None]) -> dict[str, Any]:
    first, count, machines, faults = job
    found, abstract, spent, kept = [], set(), Counter(), []
    for seed in range(first, first + count):
        sim = random_sim(SUT_, seed, machines, faults, make=_kind("random"))
        out = sim.run()
        spent[out["faults"]] += 1
        abstract |= sim.abstract
        kept += [sim.written(f"seed-{seed}")] if WATCH else []
        found += [{"seed": seed, "machines": sim.sc.machines, "faults": out["faults"], "cooperative": sim.sc.cooperative, **v}
                  for v in out["violations"]]
        if out["errors"]:
            found.append({"seed": seed, "rule": "error", "detail": out["errors"][0]})
    return {"kind": "random", "runs": count, "found": found, "abstract": abstract, "spent": spent, **_judged("random", kept)}


def _call(job: tuple[Any, Any]) -> dict[str, Any]:
    return job[0](job[1])


def explore(src: str, *, n_random: int, jobs: int, systematic: bool = True, first_seed: int = 0,
            machines: int | None = None, faults: int | None = None, stop_early: bool = False, thin: int = 1, watch: str = "") -> dict[str, Any]:
    from scenarios import BASE

    todo: list[tuple[Any, Any]] = []
    chunk = 25
    todo += [(_random, (s, min(chunk, first_seed + n_random - s), machines, faults)) for s in range(first_seed, first_seed + n_random, chunk)]
    started = time.monotonic()
    cpu = os.times()
    runs: Counter[str] = Counter()
    found: list[dict[str, Any]] = []
    abstract: dict[str, set[Any]] = {"systematic": set(), "random": set()}
    failed: list[str] = []
    watched: dict[str, list[dict[str, Any]]] = {"systematic": [], "random": []}
    ctx = mp.get_context("spawn")
    with ctx.Pool(jobs, initializer=_init, initargs=(src, watch)) as pool:
        if systematic:
            sizes = pool.map(_size, range(len(BASE)), chunksize=1)
            todo = [(_systematic, (i, p, n // 60 + 1)) for i, n in sorted(sizes, key=lambda x: -x[1]) for p in range(0, n // 60 + 1, thin)] + todo
        for out in pool.imap_unordered(_call, todo):
            runs[out["kind"]] += out["runs"]
            abstract[out["kind"]] |= out["abstract"]
            watched[out["kind"]] += [out["watched"]] if "watched" in out else []
            for f in out["found"]:
                f["campaign"] = out["kind"]
                if "scenario" in out:
                    f["scenario"] = out["scenario"]
                (failed.append(f["detail"]) if f["rule"] == "error" else found.append(f))
            if stop_early and found:
                pool.terminate()
                break
    end = os.times()
    found.sort(key=lambda f: json.dumps(f, sort_keys=True, default=str))
    return {"runs": dict(runs), "wall_s": round(time.monotonic() - started, 1),
            "cpu_s": round(end.children_user + end.children_system - cpu.children_user - cpu.children_system, 1),
            "by_rule": dict(Counter(f["rule"] for f in found)), "found": found, "errors": Counter(failed).most_common(5),
            "abstract_states": {k: len(v) for k, v in abstract.items()}, "_abstract": abstract, "_watched": watched}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--out")
    ap.add_argument("--random", type=int, default=4000)
    ap.add_argument("--no-systematic", action="store_true")
    ap.add_argument("--thin", type=int, default=1, help="only every n-th block of the single-fault runs")
    ap.add_argument("--jobs", type=int, default=12)
    ap.add_argument("--watch", choices=("all", "random"), default="")
    a = ap.parse_args()
    out = explore(a.src, n_random=a.random, jobs=a.jobs, systematic=not a.no_systematic, thin=a.thin, watch=a.watch)
    out.pop("_abstract")
    seen_by_model = out.pop("_watched")
    if a.watch:
        from watch import write

        write(Path(a.src).name, seen_by_model["systematic"], seen_by_model["random"])
    if a.out:
        Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k != "found"}, ensure_ascii=False))
    seen: Counter[Any] = Counter()
    for f in out["found"]:
        key = (f["rule"], f.get("scenario"), f["campaign"])
        seen[key] += 1
        if seen[key] <= 3:
            print(json.dumps(f, ensure_ascii=False))
    print(dict(Counter((f["rule"], f.get("scenario", "random")) for f in out["found"])))


if __name__ == "__main__":
    main()
