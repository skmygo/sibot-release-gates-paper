"""A fixed sample of everything, run again and compared with the committed results.  Minutes instead of hours.

    python experiments/quick.py [--jobs 20]
"""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from versions import PYTHON, ROOT, export  # noqa: E402

NEWEST, SEEDS, PER_KIND = "df05677", 200, 3
SUT_: Any = None


def _init(src: str) -> None:
    global SUT_
    from sim import load

    SUT_ = load(src)


def _again(case: tuple[Any, ...]) -> tuple[Any, list[str]]:
    """The rules one stored case breaks when it is run again."""
    from explore import random_sim
    from scenarios import BASE
    from sim import Planned, Sim

    if case[0] == "seed":
        sim = random_sim(SUT_, case[1])
    else:
        _, name, kind, k, what = case
        sim = Sim(SUT_, next(s for s in BASE if s.name == name), faults=Planned({(kind, k): what}))
    return case, sorted(v["rule"] for v in sim.run()["violations"])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=20)
    a = ap.parse_args()
    src, bad = export(NEWEST), []

    def say(what: str, ok: bool, detail: str = "") -> None:
        print(f"{'ok  ' if ok else 'BAD '} {what} {detail}", flush=True)
        if not ok:
            bad.append(what)

    committed = json.loads((ROOT / f"results/versions/{NEWEST}.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(dir=ROOT / ".cache") as tmp:
        out = Path(tmp) / "r.json"
        subprocess.run([PYTHON, "experiments/rule1.py", "--src", str(src), "--jobs", str(a.jobs), "--out", str(out)], cwd=ROOT, check=True, capture_output=True)
        now = json.loads(out.read_text(encoding="utf-8"))
        for layer in ("table", "gate", "program"):
            now[layer].pop("edges", None)
            same = {k: v for k, v in now[layer].items() if k != "wall_s"} == {k: v for k, v in committed["rule1"][layer].items() if k != "wall_s"}
            say(f"rule 1, {layer} layer", same, f"{now[layer]['cells' if layer == 'table' else 'cases']} cases")
        got = subprocess.run([PYTHON, "experiments/holes.py", "--src", str(src), "--out", str(out)], cwd=ROOT, check=True, capture_output=True, text=True)
        say("open holes", all(x["reproduced"] and not x["control"] for x in json.loads(out.read_text(encoding="utf-8"))), f"{len(got.stdout.splitlines())} runs")

    want: dict[Any, list[str]] = {("seed", s): [] for s in range(SEEDS)}
    for f in committed["explore"]["found"]:
        if f["campaign"] == "random":
            if f["seed"] < SEEDS:
                want[("seed", f["seed"])].append(f["rule"])
        elif f["fault"]:
            want.setdefault(("single", f["scenario"], *f["fault"]), []).append(f["rule"])
    with mp.get_context("spawn").Pool(a.jobs, initializer=_init, initargs=(str(src),)) as pool:
        differ = [c for c, rules in pool.imap_unordered(_again, list(want), chunksize=8) if rules != sorted(want[c])]
    say("simulation", not differ, f"{SEEDS} seeds and all {len(want) - SEEDS} single faults that broke a rule{'; differ: ' + str(differ[:3]) if differ else ''}")

    got = subprocess.run([sys.executable, "experiments/attribute.py", "--jobs", str(max(a.jobs // 2, 1))], cwd=ROOT, capture_output=True, text=True)
    say("historical defects", got.returncode == 0, f"{len(got.stdout.splitlines())} stored runs before and after the fix")

    with tempfile.TemporaryDirectory(dir=ROOT / ".cache") as tmp:            # D29: the model refuses runs that the rules let pass
        before, after = "e72ec39", "53cb139"
        out = Path(tmp) / "cause.json"
        subprocess.run([PYTHON, "experiments/cause.py", "--only", before, "--out", str(out)], cwd=ROOT, check=True, capture_output=True)
        same = json.loads(out.read_text(encoding="utf-8"))["versions"] == {before: json.loads((ROOT / "results/cause.json").read_text(encoding="utf-8"))["versions"][before]}
        names = json.loads((ROOT / f"results/same_runs/{before}.json").read_text(encoding="utf-8"))["refused"]["settle run"]
        got = subprocess.run([PYTHON, "experiments/cause.py", "--src", str(export(after)), "--names", json.dumps(names)], cwd=ROOT, check=True, capture_output=True, text=True)
        left = [n for n, said in json.loads(got.stdout.strip().splitlines()[-1]).items() if said]
        say("Lean on the runs that show D29", same and bool(names) and not left, f"{len(names)} refused before the fix, {len(left)} after it")

    got = subprocess.run([PYTHON, "experiments/saturation_batches.py", "--src", str(src), "--jobs", str(a.jobs), "--check", "500"], cwd=ROOT, capture_output=True, text=True)
    say("corrected criterion T3", got.returncode == 0, "the first 500 runs of every part of batch 1")

    from loosen import OUT
    from mutants import apply, generate, sample

    picked, seen = [], {}
    places = sample(generate(src))
    for m in places:
        sim = json.loads((ROOT / OUT / f"{m['id']}.sim.json").read_text(encoding="utf-8"))
        if sim["caught"] and sim["by"] != "died" and sim["wall_s"] < 60 and seen.setdefault(sim["by"], 0) < PER_KIND:
            seen[sim["by"]] += 1
            picked.append((m, sim))
    listed = {m["id"]: m for m in json.loads((ROOT / "data/mutants.json").read_text(encoding="utf-8"))["mutants"]}
    say("loosened versions are drawn again", all(listed[m["id"]]["new_sha256"] == sha256(m["new"].encode()).hexdigest()[:16] for m in places) and len(listed) == len(places), f"{len(places)}")

    def loosened(pair: tuple[dict[str, Any], dict[str, Any]]) -> bool:
        import shutil

        m, sim = pair
        with tempfile.TemporaryDirectory(dir=ROOT / ".cache") as tmp:
            copy = Path(tmp) / "sut"
            shutil.copytree(src, copy, symlinks=True, ignore=shutil.ignore_patterns("__pycache__"))
            apply(m, copy)
            subprocess.run([PYTHON, "experiments/loosen.py", "one", "--src", str(copy), "--out", f"{tmp}/out.json"], cwd=ROOT, check=True, capture_output=True)
            again = json.loads(Path(f"{tmp}/out.json").read_text(encoding="utf-8"))
        return (again["caught"], again["by"], again["detail"].get("rule")) == (True, sim["by"], sim["detail"].get("rule"))

    with ThreadPoolExecutor(a.jobs) as pool:
        same = list(pool.map(loosened, picked))
    say("loosened versions", all(same), f"{len(same)} caught ones run again")
    sys.exit(bool(bad))


if __name__ == "__main__":
    main()
