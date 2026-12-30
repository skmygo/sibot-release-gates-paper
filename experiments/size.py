"""How large the studied version is.  Writes results/size.json."""

from __future__ import annotations

import json
import re

from versions import ROOT, export, git


def lines(*folders: str) -> int:
    base = export("df05677")
    return sum(len(p.read_text(encoding="utf-8").splitlines()) for f in folders for p in (base / f).glob("*.py"))


if __name__ == "__main__":
    tail = json.loads((ROOT / "results/mutants/M000.tests.json").read_text(encoding="utf-8"))["tail"]
    out = {"commits": int(git("rev-list", "--count", "df05677")), "tests": int(re.search(r"(\d+) passed", tail)[1]),
           "server_lines": lines("app/work", "app/fleet"), "worker_lines": lines("worker")}
    (ROOT / "results/size.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(out)
