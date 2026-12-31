"""Shows the Lean model the very runs that the simulation judges (explore.py --watch, loosen.py).

Added after the results of conform.py were known: conform.py records one fixed small sample per version, the simulation judges up
to twenty times as many runs.  A watched run is an ordinary run whose events are also written down, so the same run is judged twice.

Results: results/same_runs/<version or modification>.json.  A version from which a defect was removed later and the newest one: every
single fault and seeds 0-1999.  A version that only serves as the repaired side of a pair: the seeds.  A loosened version that neither
the project's tests nor the simulation stopped: the runs of loosen.py.  `refused` maps the kind of the refused event to the runs.

`two_open_runs` needs no Lean: the runs in which the database, after some transaction, holds two open runs of one item.  It is the
invariant `one open run` of Gate.Proofs, checked where the simulator could have checked it.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

from sut import HOOK, rows
from traces import OPEN, Traced, install
from versions import ROOT

OUT = ROOT / "results/same_runs"
CONFORM = ROOT / ".lake/build/bin/conform"
Run = tuple[str, str, bool]                          # name, events, two open runs of one item at some moment
__all__ = ["Watched", "install", "judge", "write"]


class Watched(Traced):
    two = False

    def committed(self) -> None:
        super().committed()
        live = Counter(r["item_id"] for r in rows("SELECT item_id, state FROM runs WHERE item_id IS NOT NULL") if r["state"] in OPEN)
        self.two = self.two or any(n > 1 for n in live.values())

    def run(self) -> dict[str, Any]:
        try:
            return super().run()
        finally:
            HOOK.after = None                                # the next simulation in this process may be an unwatched one

    def written(self, name: str) -> Run:
        return name, self.text(name), self.two


def judge(runs: list[Run]) -> dict[str, Any]:
    """Asks the model about some finished runs."""
    with tempfile.NamedTemporaryFile("w", dir=ROOT / ".cache", suffix=".txt", encoding="utf-8") as f:
        f.write("".join(text for _, text, _ in runs))
        f.flush()
        lines = subprocess.run([str(CONFORM), f.name], capture_output=True, text=True, check=True).stdout.strip().splitlines()
    words = lines[-1].split()
    refused = [line.removeprefix("rejected ").split(": ") for line in lines[:-1]]
    return {"traces": int(words[1]), "steps": int(words[3]), "two": [name for name, _, two in runs if two],
            "refused": [[a.split(" at ")[0], event_kind(b)] for a, b in refused]}


def event_kind(event: str) -> str:
    """`settle 3 run 18` -> `settle run`; the other events by their name."""
    words = event.split()
    return " ".join([words[0], *(w for w in words[1:] if not w.isdigit())])


def order(name: str) -> tuple[Any, ...]:
    return tuple(int(w) if w.isdigit() else -1 for w in name.replace("-", ":").split(":")), name


def write(subject: str, single: list[dict[str, Any]], seeds: list[dict[str, Any]]) -> None:
    refused: dict[str, list[str]] = {}
    for run, event in (x for p in single + seeds for x in p["refused"]):
        refused.setdefault(event, []).append(run)
    n = {"single": sum(p["traces"] for p in single), "random": sum(p["traces"] for p in seeds)}
    out = {"subject": subject, "traces": sum(n.values()), **n, "steps": sum(p["steps"] for p in single + seeds), "rejected": sum(map(len, refused.values())),
           "refused": {k: sorted(v, key=order) for k, v in sorted(refused.items())}, "two_open_runs": sorted((x for p in single + seeds for x in p["two"]), key=order)}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{subject}.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
