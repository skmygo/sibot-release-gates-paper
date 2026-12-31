"""Fails when a theorem rests on anything but Lean's own three axioms, or when the sources contain a way around a proof."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ALLOWED = {"propext", "Classical.choice", "Quot.sound"}
ROOT = Path(__file__).resolve().parent.parent

lines = [x for x in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines() if x.strip()]
used = {a.strip() for x in lines if (m := re.search(r"depends on axioms: \[(.*)\]", x)) for a in m[1].split(",")}
asked = len(re.findall(r"^#print axioms", (ROOT / "lean/Axioms.lean").read_text(encoding="utf-8"), re.M))
words = [f"{p.relative_to(ROOT)}: {w}" for p in (ROOT / "lean").rglob("*.lean") if p.name != "Axioms.lean"
         for w in re.findall(r"\b(sorry|admit|native_decide|axiom|unsafe|implemented_by)\b", p.read_text(encoding="utf-8"))]
print(f"{len(lines)} of {asked} theorems checked; axioms used: {sorted(used)}; forbidden words: {words or 'none'}")
sys.exit(bool(used - ALLOWED) or len(lines) != asked or bool(words) or any("sorryAx" in x or "error" in x for x in lines))
