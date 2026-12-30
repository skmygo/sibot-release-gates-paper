"""Compares two result folders.  Time measurements differ from run to run; everything else must be the same.

    python experiments/compare.py OLD NEW
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

TIMES = {"wall_s", "cpu_s", "spent", "tail", "median_s"}     # `tail` is pytest's last line, which ends in seconds


def clean(x: Any, name: str) -> Any:
    if isinstance(x, dict):
        out = {k: clean(v, name) for k, v in x.items() if k not in TIMES}
        if name.endswith(".tests.json") and "caught" in x:   # a test that is only slow under load may fail once and pass alone
            return {"caught": x["caught"], "failed": (x.get("again") or x)["failed"] if x["caught"] else []}
        if "own" in x and "fix_tests" in x:
            return {"own_fails": bool((x["own"].get("again") or x["own"])["failed"]), "fix_tests_fail": x["fix_tests"]["exit"] != 0}
        return out
    return [clean(v, name) for v in x] if isinstance(x, list) else x


def main() -> None:
    old, new = Path(sys.argv[1]), Path(sys.argv[2])
    a, b = ({str(p.relative_to(d)): p for p in d.rglob("*.json") if p.name != "summary.json"} for d in (old, new))
    differ = sorted(set(a) ^ set(b))
    for name in sorted(set(a) & set(b)):
        x, y = (clean(json.loads(p.read_text(encoding="utf-8")), name) for p in (a[name], b[name]))
        if x != y:
            differ.append(name)
    print(f"{len(set(a) | set(b))} result files, {len(differ)} differ{': ' + ', '.join(differ[:20]) if differ else ''}")
    sys.exit(bool(differ))


if __name__ == "__main__":
    main()
