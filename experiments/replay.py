"""Enumeration and simulation on the versions before and after every historical fix.

    python experiments/replay.py [--jobs 20] [--random 2000] [--only sha,sha]
Writes results/versions/<sha>.json, one file per version, and what the Lean model says about the same runs (watch.py); existing files are kept.

A version from which a defect was removed later gets every single-fault run.  A version that only serves as the repaired
side of a pair gets every third block of them.  The program layer of rule 1 only looks for rule 1, so it only runs on the
pairs of rule 1 and on the newest version.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import time

from versions import PYTHON, ROOT, export, has_manager, history, sha

OUT = ROOT / "results/versions"


def run(args: list[str]) -> str:
    return subprocess.run([PYTHON, *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout


def check(version: str, jobs: int, n_random: int, thin: int, program: bool) -> None:
    src = str(export(version))
    out: dict = {"version": version, "manager": has_manager(version), "thin": thin}
    started = time.monotonic()
    tmp = ROOT / f".cache/{version}.json"
    run(["experiments/rule1.py", "--src", src, "--jobs", str(jobs), "--out", str(tmp),
         "--layers", "table,gate,program" if program else "table,gate"])
    out["rule1"] = json.loads(tmp.read_text(encoding="utf-8"))
    out["rule1"]["table"].pop("edges", None)
    if out["manager"]:
        run(["experiments/explore.py", "--src", src, "--jobs", str(jobs), "--random", str(n_random), "--thin", str(thin), "--out", str(tmp),
             "--watch", "all" if thin == 1 else "random"])
        out["explore"] = json.loads(tmp.read_text(encoding="utf-8"))
        out["intake"] = json.loads(run(["experiments/intake.py", "--src", src, "--seeds", "15"]).strip().splitlines()[-1])
    out["wall_s"] = round(time.monotonic() - started, 1)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{version}.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(version, out["wall_s"], out.get("explore", {}).get("by_rule"), flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=20)
    ap.add_argument("--random", type=int, default=2000)
    ap.add_argument("--only")
    a = ap.parse_args()
    defects = history()["included"]
    newest = sha("df05677")
    before = {sha(d["fix"] + "~1") for d in defects} | {newest}
    rule_1 = {sha(d["fix"] + tail) for d in defects if d["rule"].startswith("R1") for tail in ("~1", "")} | {newest}
    todo = [sha(x) for x in a.only.split(",")] if a.only else [newest, *(sha(d["fix"] + tail) for d in defects for tail in ("~1", ""))]
    for version in dict.fromkeys(todo):
        if not (OUT / f"{version}.json").exists():
            check(version, a.jobs, a.random, 1 if version in before else 3, version in rule_1)


if __name__ == "__main__":
    main()
