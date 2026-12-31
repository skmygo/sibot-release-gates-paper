"""What the Lean side notices, by the mechanical definition of criteria/lean-criterion.md:
the exported transition table no longer compiles, or the model refuses a recorded trace.

    python experiments/conform.py [--jobs 20] [--only df05677,M001]
Writes results/conform/<version or modification>.json.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from mutants import apply, generate, sample
from versions import PYTHON, ROOT, export, has_manager, history, sha

OUT = ROOT / "results/conform"
CONFORM = ROOT / ".lake/build/bin/conform"
RANDOM, SINGLES, FIRST = 500, 300, 10_000       # seeds that were not looked at while the model was written
LIMIT_S = 1800                                   # it takes about two minutes, one modification ten


def elan() -> dict[str, str]:
    return {**os.environ, "PATH": f"{Path.home() / '.elan/bin'}:{os.environ['PATH']}"}


def check(name: str, src: Path) -> None:
    path = OUT / f"{name}.json"
    if path.exists():
        return
    out: dict = {"subject": name}
    with tempfile.TemporaryDirectory(dir=ROOT / ".cache") as tmp:
        table, traces = Path(tmp) / "Table.lean", Path(tmp) / "traces.txt"
        got = subprocess.run([PYTHON, "experiments/export_table.py", "--src", str(src), "--out", str(table)], cwd=ROOT, capture_output=True, text=True)
        if got.returncode:
            out["table"] = {"ok": False, "why": got.stderr.strip().splitlines()[-1][:300]}
        else:
            lean = subprocess.run(["lake", "env", "lean", str(table)], cwd=ROOT, capture_output=True, text=True, env=elan())
            out["table"] = {"ok": lean.returncode == 0, "why": lean.stdout.replace(str(table), "Table.lean")[:300]}
        if has_manager("df05677") and (src / "app/work/manager.py").exists():
            args = [PYTHON, "experiments/traces.py", "--src", str(src), "--out", str(traces), "--random", str(RANDOM), "--singles", str(SINGLES), "--seed", str(FIRST)]
            try:
                got = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, timeout=LIMIT_S)
            except subprocess.TimeoutExpired:                # a modification can make the work loop spin
                got = subprocess.CompletedProcess(args, 1, "", "did not finish")
            if got.returncode:
                out["traces"] = {"failed": got.stderr.strip().splitlines()[-1][:300]}
            else:
                lines = subprocess.run([str(CONFORM), str(traces)], capture_output=True, text=True, check=True).stdout.strip().splitlines()
                words = lines[-1].split()
                rejected = [line.removeprefix("rejected ").split(": ") for line in lines[:-1]]
                out["traces"] = {"traces": int(words[1]), "steps": int(words[3]), "rejected": int(words[5]),
                                 "where": [[a.split(" at ")[0], b] for a, b in rejected]}
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(name, out["table"]["ok"], {k: v for k, v in out.get("traces", {}).items() if k != "where"}, flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=20)
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    only = [x for x in a.only.split(",") if x]
    versions = list(dict.fromkeys(["df05677", *(sha(d["fix"] + tail) for d in history()["included"] for tail in ("~1", ""))]))
    base = export("df05677")

    def version(name: str) -> None:
        if not only or name in only:
            check(name, export(name))

    def mutant(m: dict) -> None:
        if only and m["id"] not in only:
            return
        with tempfile.TemporaryDirectory(dir=ROOT / ".cache") as tmp:
            src = Path(tmp) / "sut"
            shutil.copytree(base, src, symlinks=True, ignore=shutil.ignore_patterns("__pycache__"))
            apply(m, src)
            check(m["id"], src)

    with ThreadPoolExecutor(a.jobs) as pool:
        list(pool.map(version, versions))
        list(pool.map(mutant, sample(generate(base))))


if __name__ == "__main__":
    main()
