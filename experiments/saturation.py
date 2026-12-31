"""Criterion T3: does the set of abstract states stop growing when the scale grows from (2, 2) to (3, 3)?

    python experiments/saturation.py --src PATH [--runs 2000] [--jobs 20]
Writes results/saturation.json.  The same scale with fresh seeds is the control: it shows how much of the growth is
only more sampling.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from explore import explore
from versions import ROOT


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--runs", type=int, default=2000)
    ap.add_argument("--jobs", type=int, default=20)
    ap.add_argument("--out", default=str(ROOT / "results/saturation.json"))
    a = ap.parse_args()

    def states(machines: int, faults: int, first: int) -> tuple[set, dict]:
        got = explore(a.src, n_random=a.runs, jobs=a.jobs, systematic=False, first_seed=first, machines=machines, faults=faults)
        return got["_abstract"]["random"], {"runs": a.runs, "states": len(got["_abstract"]["random"]), "by_rule": got["by_rule"]}

    first = 100_000
    small, s = states(2, 2, first)
    again, c = states(2, 2, first + a.runs)
    large, b = states(3, 3, first)
    out = {"small": s, "same_scale_fresh_seeds": {**c, "new": len(again - small), "new_share": round(len(again - small) / len(again), 4)},
           "large": {**b, "new": len(large - small), "new_share": round(len(large - small) / len(large), 4),
                     "new_against_both_small": len(large - small - again),
                     "new_share_against_both_small": round(len(large - small - again) / len(large), 4)},
           "threshold": 0.05}
    out["t3"] = out["large"]["new_share"] > out["threshold"]
    Path(a.out).write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(out))


if __name__ == "__main__":
    main()
