"""One fixed, minimal run for every way in which the studied version still breaks a rule.

    python experiments/holes.py --src PATH [--out results/holes.json]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from flaky import Flaky  # noqa: E402
from scenarios import BASE  # noqa: E402
from sim import ItemSpec, Planned, Scenario, Sim, load  # noqa: E402

SCENARIO = {s.name: s for s in BASE}
CASES: list[dict[str, Any]] = [
    {"id": "H1", "scenario": "script-status", "fault": ("ext", 2, "after"), "rule": "R2-deploy", "found_by": "simulation",
     "what": "setting without a version to look for: worker dies between release and report, the same commit is released again"},
    {"id": "H2", "scenario": "script-status", "fault": ("ext", 2, "error"), "rule": "R3-merged", "found_by": "simulation",
     "what": "same kind of setting: the release command fails, the old version still answers 200, the item is reported as released"},
    {"id": "H3", "scenario": "push-bad", "fault": ("ext", 2, "after"), "rule": "R3-merged", "found_by": "simulation",
     "what": "worker dies between rolling a bad change back and reporting it: the next check finds the site healthy, the item is reported as released"},
    {"id": "H4", "scenario": "script-plan-bad", "fault": ("ext", 5, "during"), "rule": "R2-deploy", "found_by": "simulation",
     "what": "the release command outlives its worker: the next worker looks too early and starts it again"},
    {"id": "H5", "scenario": "push-self-bad", "fault": ("ext", 2, "before"), "rule": "R3-stall", "found_by": "simulation",
     "what": "the dispatcher releases itself, the new version does not start, and the one worker that was to roll it back dies: nobody is left"},
    {"id": "H6", "scenario": "script-one", "fault": ("ext", 2, "after"), "rule": "R2-deploy", "found_by": "Lean model",
     "what": "worker dies between release and report, and the next worker's one look at the version gets no answer: released again"},
]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--out")
    a = ap.parse_args()
    sut = load(a.src)
    out = []
    for case in CASES:
        kind, k, what = case["fault"]
        sc: Scenario = SCENARIO[case["scenario"]]
        calm = Sim(sut, sc).run()["violations"]
        if case["id"] == "H6":
            sim: Any = Flaky(sut, Scenario("script-one", "script", [ItemSpec()]), 0, Planned({(kind, k): what}))
            sim.nth, sim.seen = 2, set()
        else:
            sim = Sim(sut, sc, faults=Planned({(kind, k): what}))
        got = sim.run()["violations"]
        out.append({**case, "without_fault": len(calm), "reproduced": any(v["rule"] == case["rule"] for v in got), "violations": got})
        print(case["id"], out[-1]["reproduced"], [v["rule"] for v in got], "without fault:", len(calm))
    if a.out:
        Path(a.out).write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
