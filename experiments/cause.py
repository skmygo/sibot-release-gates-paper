"""Why the Lean model refuses runs of the historical versions.  Added together with watch.py.

    python experiments/cause.py [--jobs 12] [--only e72ec39]
Repeats every refused run of results/conform and results/same_runs that belongs to a historical version and answers two questions:
what was going on when the model refused, read off the events before; and whether the model still refuses the run when nothing but
the one line that repaired D29 is put into that version.  Writes results/cause.json.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from versions import PYTHON, ROOT, export, git, history, sha  # noqa: E402

FILE, FIX, FUNCTION = "app/work/manager.py", "53cb139", "def orphan("


def line(version: Path) -> str:
    """The condition that the fix of D29 changed: the first line of the function (the private source is not quoted here)."""
    return (version / FILE).read_text(encoding="utf-8").split(FUNCTION)[1].splitlines()[1]


def again(src: str, names: list[str]) -> dict[str, list[str]]:
    """In a process of its own: name -> [kind of the refused event, what was going on], or [] when the model accepts the run."""
    from explore import random_sim
    from scenarios import BASE
    from sim import Planned, load
    from watch import Watched, install, judge

    sut, out = load(src), {}
    install(sut)
    for name in names:
        if name.startswith("seed-"):
            sim = random_sim(sut, int(name.removeprefix("seed-")), make=Watched)
        else:
            scenario, *fault = name.split(":")
            sc = next(s for s in BASE if s.name == scenario)
            sim = Watched(sut, sc, faults=Planned({(fault[0], int(fault[1])): fault[2]} if fault else {}))
        sim.run()
        said = judge([sim.written(name)])
        out[name] = [said["refused"][0][1], situation(sim.events, said["steps"] - 1)] if said["refused"] else []
    return out


def situation(events: list[str], at: int) -> str:
    """Follows the events before number `at`, the refused one."""
    open_runs: dict[str, str] = {}                           # run -> item
    releasing: dict[str, str] = {}                           # machine -> run
    item_of: dict[str, str] = {}
    for event in events[:at]:
        what, *w = event.split()
        if what == "start" or (what == "settle" and w[1] == "run"):
            run, item = (w[0], w[1]) if what == "start" else (w[2], w[0])
            open_runs[run] = item_of[run] = item
        elif what == "revive":
            open_runs[w[0]] = item_of[w[0]]
        elif what == "finish":
            open_runs.pop(w[0], None)
        elif what in ("look", "watch"):
            releasing[w[0]] = w[1]
        elif what in ("free", "die"):
            releasing.pop(w[0], None)
    what, *w = events[at].split()
    if what == "settle" and w[1] == "run" and w[0] in open_runs.values():
        return "the item has an open run already"
    if what in ("look", "watch") and w[0] in releasing:
        return "the machine is in another release routine"
    if what == "abandon":
        later = [e.split() for e in events[at + 1:]]
        taken = any((e[0] == "settle" and e[1] == w[0]) or (e[0] == "start" and e[2] == w[0]) for e in later)
        return "nobody had the item for a minute, then the periodic pass took it up" if taken else "the item is left for good"
    return "other"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=12)
    ap.add_argument("--only", default="")
    ap.add_argument("--src")
    ap.add_argument("--names")
    ap.add_argument("--out", default="results/cause.json")
    a = ap.parse_args()
    if a.names:
        print(json.dumps(again(a.src, json.loads(a.names))))
        return
    only = [x for x in a.only.split(",") if x]
    refused: dict[str, dict[str, list[str]]] = {}
    versions = dict.fromkeys(sha(d["fix"] + tail) for d in history()["included"] for tail in ("~1", ""))
    broken, repaired_line = line(export(f"{FIX}~1")), line(export(FIX))
    order = [c[:7] for c in git("rev-list", "--reverse", "--topo-order", "df05677").split()]
    for v in versions:
        fixed, same = (ROOT / f"results/{x}/{v}.json" for x in ("conform", "same_runs"))
        names = {"fixed": [n for n, _ in json.loads(fixed.read_text(encoding="utf-8")).get("traces", {}).get("where", [])] if fixed.exists() else [],
                 "same": [n for ns in json.loads(same.read_text(encoding="utf-8"))["refused"].values() for n in ns] if same.exists() else []}
        if any(names.values()) and (not only or v in only):
            refused[v] = names

    def ask(src: Path, names: list[str]) -> dict[str, list[str]]:
        out = subprocess.run([PYTHON, __file__, "--src", str(src), "--names", json.dumps(names)], cwd=ROOT, capture_output=True, text=True)
        if out.returncode:
            sys.exit(f"{src.name}: {out.stderr.strip().splitlines()[-1][:300]}")
        return json.loads(out.stdout.strip().splitlines()[-1])

    def check(v: str) -> tuple[str, dict[str, Any]]:
        names = sorted({n for ns in refused[v].values() for n in ns})
        with tempfile.TemporaryDirectory(dir=ROOT / ".cache") as tmp:
            src = Path(tmp) / v
            shutil.copytree(export(v), src, symlinks=True, ignore=shutil.ignore_patterns("__pycache__"))
            code = (src / FILE).read_text(encoding="utf-8")
            if code.count(broken) != 1:
                sys.exit(f"{v}: the line that D29 is about is not there")
            (src / FILE).write_text(code.replace(broken, repaired_line), encoding="utf-8")
            plain, repaired = ask(export(v), names), ask(src, names)
        out: dict[str, Any] = {}
        for group, ns in refused[v].items():
            seen: dict[str, Counter[str]] = {}
            for n in ns:
                if not plain[n]:
                    sys.exit(f"{v} {n}: not refused this time")
                c = seen.setdefault(plain[n][0], Counter())
                c["refused"] += 1
                c[plain[n][1]] += 1
                c["accepted with the line of D29"] += not repaired[n]
            out[group] = {k: dict(sorted(c.items())) for k, c in sorted(seen.items())}
        return v, out

    with ThreadPoolExecutor(a.jobs) as pool:
        out = dict(pool.map(check, refused))
    for v, groups in out.items():
        print(v, json.dumps(groups))
    if not only or a.out != "results/cause.json":
        (ROOT / a.out).write_text(json.dumps({"oldest first": sorted(versions, key=order.index), "versions": out}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
