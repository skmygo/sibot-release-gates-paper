"""The Lean proof of release-once needs the look at the running version to be right.  Is that provision real?

Added after the model was written, and reported apart from the campaigns.  One change to a repository whose setting
names the version; the worker dies between the release and its report.  Alone this is handled: the next worker looks,
sees the version and does not release again.  Here that one look gets no answer (connection refused).

    python experiments/flaky.py --src PATH [--seeds 60]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sim import ItemSpec, Planned, Scenario, Sim, load  # noqa: E402


class Flaky(Sim):
    """The k-th look before a release gets no answer."""
    nth, looks = 0, 0
    seen: set[int]

    def drive(self, mach: Any, local: Any, reply: Any) -> None:
        op, run = local.op, local.payload["id"]
        if op is not None and op.request is not None and op.request[0] == "probe" and local.payload["op"] == "deploy_guard" and run not in self.seen:
            self.seen.add(run)
            self.looks += 1
            if self.looks == self.nth:
                self.note("fault", kind="one probe gets no answer", machine=mach.name)
                reply = (None, b"")
        super().drive(mach, local, reply)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--seeds", type=int, default=60)
    ap.add_argument("--out")
    a = ap.parse_args()
    sut = load(a.src)
    plain, hit = 0, []
    for seed in range(a.seeds):
        for nth in (0, 2):                                   # 0: every look is answered; 2: the look after the restart is not
            sim = Flaky(sut, Scenario("script-one", "script", [ItemSpec()]), seed, Planned({("ext", 2): "after"}))
            sim.nth, sim.seen = nth, set()
            got = [v for v in sim.run()["violations"] if v["rule"] == "R2-deploy"]
            if nth == 0:
                plain += len(got)
            elif got:
                hit.append({"seed": seed, **got[0]})
    out = {"seeds": a.seeds, "released_twice_when_every_look_is_answered": plain, "released_twice_when_one_look_is_not": len(hit), "examples": hit[:3]}
    print(json.dumps(out))
    if a.out:
        Path(a.out).write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
