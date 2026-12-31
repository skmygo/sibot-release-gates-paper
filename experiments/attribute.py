"""Runs again, for every historical defect said to be caught, the one case that shows it: broken before the fix, fine after.

    python experiments/attribute.py [--jobs 8] [--only D03,D09]
Reads data/attribution.json, writes results/attribution.json, fails when a case does not show what the file claims.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from versions import PYTHON, ROOT, export, history  # noqa: E402

INTAKE_SEEDS = 15


def one(src: str, case: dict[str, Any]) -> list[str]:
    """In a process of its own (one version per process): the rules this case breaks."""
    layer = case["layer"]
    if layer == "table":
        import rule1
        from sut import SUT

        return ["R1-state"] if rule1.table(SUT(Path(src), core_only=True))["unverified_into_gated"] else []
    if layer == "intake":
        out = subprocess.run([sys.executable, str(ROOT / "experiments/intake.py"), "--src", src, "--seeds", str(INTAKE_SEEDS)],
                             capture_output=True, text=True, check=True).stdout
        return ["R2-intake"] if json.loads(out.strip().splitlines()[-1])["violations"] else []
    from sim import Planned, Sim, load

    sut = load(src)
    if layer == "program":
        import rule1

        rule1._SUT = sut
        shape = tuple(tuple(x) if isinstance(x, list) else x for x in case["shape"])
        return sorted({f["rule"] for f in rule1._program([shape])[0]})
    if layer == "single":
        from scenarios import BASE

        kind, k, what = case["fault"] or (None, 0, None)
        sc = next(s for s in BASE if s.name == case["scenario"])
        sim = Sim(sut, sc, faults=Planned({(kind, k): what} if kind else {}))
    else:
        from explore import random_sim

        sim = random_sim(sut, case["seed"])
    return sorted({v["rule"] for v in sim.run()["violations"]})


def ask(src: Path, case: dict[str, Any]) -> list[str]:
    out = subprocess.run([PYTHON, __file__, "--src", str(src), "--case", json.dumps(case)], cwd=ROOT, capture_output=True, text=True, check=True)
    return json.loads(out.stdout.strip().splitlines()[-1])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--only", default="")
    ap.add_argument("--src")
    ap.add_argument("--case")
    a = ap.parse_args()
    if a.case:
        print(json.dumps(one(a.src, json.loads(a.case))))
        return
    claims = json.loads((ROOT / "data/attribution.json").read_text(encoding="utf-8"))["defects"]
    only = [x for x in a.only.split(",") if x]
    fixes = {d["id"]: d["fix"] for d in history()["included"]}
    todo = {i: c for i, c in claims.items() if c.get("case") and (not only or i in only)}

    def check(item: tuple[str, dict[str, Any]]) -> tuple[str, dict[str, Any]]:
        i, claim = item
        case = claim["case"]
        before, after = ask(export(fixes[i] + "~1"), case), ask(export(fixes[i]), case)
        return i, {"case": case, "before": before, "after": after, "shows": case["rule"] in before and case["rule"] not in after}

    with ThreadPoolExecutor(a.jobs) as pool:
        out = dict(pool.map(check, todo.items()))
    for i, got in out.items():
        print(i, "ok" if got["shows"] else "DOES NOT SHOW IT", got["before"], "->", got["after"])
    if not only:
        (ROOT / "results/attribution.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    sys.exit(any(not got["shows"] for got in out.values()))


if __name__ == "__main__":
    main()
