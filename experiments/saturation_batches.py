from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import explore  # noqa: E402
from versions import ROOT  # noqa: E402

OUT = ROOT / "results/saturation_batches.json"
ARMS = {"reference": (2, 2), "control": (2, 2), "large": (3, 3)}
BATCHES, BUDGETS, FIRST_SEED = 20, (500, 1000, 2000, 4000, 8000), 1_000_000
THRESHOLD, T95 = 5.0, 2.0930
CHUNK = 25


def first_seed(batch: int, arm: str) -> int:
    return FIRST_SEED + ((batch - 1) * len(ARMS) + list(ARMS).index(arm)) * BUDGETS[-1]


def _chunk(job: tuple[int, str, int, int]) -> tuple[int, str, int, set[Any], list[Any]]:
    batch, arm, first, offset = job
    out = explore._random((first + offset, CHUNK, *ARMS[arm]))
    return batch, arm, offset, out["abstract"], [f for f in out["found"] if f["rule"] == "error"]


def count(parts: dict[str, dict[int, set[Any]]], budgets: tuple[int, ...]) -> dict[str, dict[str, int]]:
    rows = {}
    for n in budgets:
        seen = {arm: set().union(*(states for offset, states in parts[arm].items() if offset < n)) for arm in ARMS}
        rows[str(n)] = {"reference": len(seen["reference"])}
        for arm in ("control", "large"):
            rows[str(n)] |= {arm: len(seen[arm]), f"{arm}_new": len(seen[arm] - seen["reference"])}
    return rows


def run(src: str, batches: int, budgets: tuple[int, ...], jobs: int, seed_of: Any = first_seed) -> dict[str, Any]:
    todo = [(b, arm, seed_of(b, arm), offset) for b in range(1, batches + 1) for offset in range(0, budgets[-1], CHUNK) for arm in ARMS]
    parts: dict[int, dict[str, dict[int, set[Any]]]] = defaultdict(lambda: defaultdict(dict))
    done = {}
    with mp.get_context("spawn").Pool(jobs, initializer=explore._init, initargs=(src,)) as pool:
        for batch, arm, offset, states, errors in pool.imap_unordered(_chunk, todo):
            if errors:
                sys.exit(f"batch {batch}, {arm}: {errors[0]}")
            parts[batch][arm][offset] = states
            if sum(map(len, parts[batch].values())) == len(ARMS) * budgets[-1] // CHUNK:
                done[batch] = {"seeds": {a: seed_of(batch, a) for a in ARMS}, "runs": count(parts.pop(batch), budgets)}
                print(f"batch {batch} finished, {len(done)} of {batches}", flush=True)
    return {str(b): done[b] for b in sorted(done)}


def share(row: dict[str, int], arm: str) -> float:
    return 100 * row[f"{arm}_new"] / row[arm]


def judge(batches: dict[str, Any], digits: int = 3) -> dict[str, Any]:
    if len(batches) != BATCHES:
        sys.exit(f"{len(batches)} batches instead of {BATCHES}")
    by_runs = {}
    for n in map(str, BUDGETS):
        rows = [b["runs"][n] for b in batches.values()]
        excess = [share(r, "large") - share(r, "control") for r in rows]
        mean, sd = statistics.mean(excess), statistics.stdev(excess)
        half = T95 * sd / BATCHES ** 0.5
        low, high = mean - half, mean + half
        by_runs[n] = {"control_share": statistics.mean(share(r, "control") for r in rows), "large_share": statistics.mean(share(r, "large") for r in rows),
                      "excess": mean, "sd": sd, "min": min(excess), "max": max(excess), "low": low, "high": high,
                      "above_threshold": sum(e > THRESHOLD for e in excess),
                      "verdict": "fires" if low > THRESHOLD else "does not fire" if high < THRESHOLD else "undecided"}
        by_runs[n] = {k: round(v, digits) if isinstance(v, float) else v for k, v in by_runs[n].items()}
    verdicts = {r["verdict"] for r in by_runs.values()}
    return {"by_runs": by_runs, "verdict": verdicts.pop() if len(verdicts) == 1 else "undecided"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--jobs", type=int, default=20)
    ap.add_argument("--check", type=int, metavar="RUNS", choices=BUDGETS)
    a = ap.parse_args()
    if a.check:
        budgets = tuple(n for n in BUDGETS if n <= a.check)
        again, stored = run(a.src, 1, budgets, a.jobs)["1"], json.loads(OUT.read_text(encoding="utf-8"))["batches"]["1"]
        same = again["seeds"] == stored["seeds"] and all(again["runs"][str(n)] == stored["runs"][str(n)] for n in budgets)
        print("same as committed" if same else f"differs: {again}")
        sys.exit(not same)
    batches = run(a.src, BATCHES, BUDGETS, a.jobs)
    out = {"threshold": THRESHOLD, "t95": T95, "scales": ARMS, "batches": batches, "summary": judge(batches)}
    OUT.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(out["summary"], indent=1))


if __name__ == "__main__":
    main()
