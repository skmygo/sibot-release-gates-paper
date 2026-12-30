"""Turns the raw results into every number and table of the paper.

    python experiments/report.py [--check]
Writes paper/generated/*.tex, docs/summary.zh.md and results/summary.json; --check only compares with the files that are there.
Reads files of this repository only, so it runs without the studied system.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
RULES = ("R1", "R2", "R3")
PARTS = {"rules": "Transition table, storage gate", "loop": "Work loop", "fleet": "Dispatching to workers",
         "worker": "Worker routines", "intake": "Message intake"}
NEWEST = "df05677"


def read(path: str) -> Any:
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def tex(text: str) -> str:
    for a, b in (("\\", r"\textbackslash "), ("&", r"\&"), ("%", r"\%"), ("_", r"\_"), ("#", r"\#")):
        text = text.replace(a, b)
    out, quote = "", False                                   # 'done' -> `done'
    for i, c in enumerate(text):
        if c == "'" and (quote or not (i and text[i - 1].isalnum())):
            out, quote = out + ("'" if quote else "`"), not quote
        else:
            out += c
    return out


def num(n: float) -> str:
    return f"{n:,}".replace(",", "{,}")


def pct(a: float, b: float) -> str:
    return f"{100 * a / b:.0f}\\%"


def history() -> tuple[dict[str, Any], str, str, str]:
    data, own, claims, shown = read("data/history.json"), read("results/own_tests.json"), read("data/attribution.json")["defects"], read("results/attribution.json")
    lean = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in (ROOT / "results/conform").glob("*.json")}
    rows, by_rule = [], {r: Counter() for r in RULES}
    for d in data["included"]:
        o, claim = own[d["fix"]], claims[d["id"]]
        tests = bool((o["own"].get("again") or o["own"])["failed"])
        layer = claim["case"]["layer"] if claim.get("case") and shown[d["id"]]["shows"] else None
        if claim.get("case") and not shown[d["id"]]["shows"]:
            sys.exit(f"{d['id']}: the stored run does not show the defect")
        enum, sim = layer in ("table", "gate", "program"), layer in ("intake", "single", "random")
        v = lean.get(o["before"], {})
        table_broken, refused = not v["table"]["ok"], bool(v.get("traces", {}).get("rejected"))
        row = {"id": d["id"], "rule": d["rule"], "what": d["what"], "given": d["id"] in data["given"], "tests": tests, "enum": enum, "sim": sim,
               "lean": claim.get("lean", False) and (table_broken or refused), "missed": None if layer else claim["missed"], "added_test_fails": o["fix_tests"]["exit"] not in (0, None)}
        rows.append(row)
        c = by_rule[d["rule"][:2]]
        c["n"] += 1
        for k in ("tests", "enum", "sim", "lean"):
            c[k] += row[k]
        c["either"] += enum or sim
    total = sum(by_rule.values(), Counter())
    keys = ("n", "tests", "enum", "sim", "either", "lean")
    small = "\n".join(f"{name} & " + " & ".join(str(c[k]) for k in keys) + r" \\" for name, c in by_rule.items())
    small += "\n\\midrule\nAll & " + " & ".join(str(total[k]) for k in keys) + r" \\"
    mark = {True: r"$\bullet$", False: "--"}
    big = "\n".join(f"{r['id']}{'*' if r['given'] else ''} & {r['rule']} & {tex(r['what'])} & {mark[r['tests']]} & {mark[r['enum']]} & {mark[r['sim']]} & {mark[r['lean']]} \\\\"
                    for r in rows)
    facts = {"rows": rows, "total": {k: total[k] for k in keys}, "commits": len({c for d in data["included"] for c in (d["fix"], *d.get("also", ()))}),
             "excluded": sum(len(v.split()) if isinstance(v, str) else len(v) for v in data["excluded"].values()),
             "given": sum(r["given"] for r in rows), "given_caught": sum(r["given"] and (r["enum"] or r["sim"]) for r in rows),
             "added_tests_fail": sum(r["added_test_fails"] for r in rows)}
    labels, why = read("data/attribution.json")["classes"], Counter(r["missed"] for r in rows if r["missed"])
    facts["missed"] = dict(why)
    missed = "\n".join(f"{tex(labels[k])} & {', '.join(r['id'] for r in rows if r['missed'] == k)} & {why[k]} \\\\" for k in labels)
    if facts["commits"] + facts["excluded"] != data["universe"]["commits"]:
        sys.exit("some commit is neither included nor excluded")
    return facts, small, big, missed


def loosened() -> tuple[dict[str, Any], str, str, str]:
    data, judged = read("data/mutants.json"), read("data/survivors.json")["why"]
    parts: dict[str, Counter[str]] = {k: Counter() for k in PARTS}
    rows, by, spent = [], Counter(), {"tests": [], "sim_caught": [], "sim_clean": []}
    for m in data["mutants"]:
        sim, tests, lean = (read(f"results/mutants/{m['id']}.sim.json"), read(f"results/mutants/{m['id']}.tests.json"), read(f"results/conform/{m['id']}.json"))
        seen = (not lean["table"]["ok"]) or bool(lean.get("traces", {}).get("rejected"))
        row = {"id": m["id"], "part": m["layer"], "op": m["op"], "tests": tests["caught"], "sim": sim["caught"], "lean": seen, "by": sim.get("by"),
               "why": None if tests["caught"] or sim["caught"] else judged[m["id"]]}
        rows.append(row)
        c = parts[m["layer"]]
        c["n"] += 1
        c["tests"] += row["tests"]
        c["sim"] += row["sim"]
        c["lean"] += row["lean"]
        c["both"] += row["tests"] and row["sim"]
        c["only_tests"] += row["tests"] and not row["sim"]
        c["only_sim"] += row["sim"] and not row["tests"]
        c["neither"] += not row["sim"] and not row["tests"]
        c["lean_only"] += row["lean"] and not row["sim"] and not row["tests"]
        by[sim.get("by")] += sim["caught"]
        spent["tests"].append(tests["wall_s"])
        spent["sim_caught" if sim["caught"] else "sim_clean"].append(sim["wall_s"])
    total = sum(parts.values(), Counter())
    keys = ("n", "tests", "sim", "both", "only_tests", "only_sim", "neither", "lean")
    small = "\n".join(f"{PARTS[k]} & " + " & ".join(str(c[x]) for x in keys) + r" \\" for k, c in parts.items())
    small += "\n\\midrule\nAll & " + " & ".join(str(total[x]) for x in keys) + r" \\"
    ops: dict[str, Counter[str]] = {}
    for r in rows:
        c = ops.setdefault(r["op"], Counter())
        c["n"] += 1
        for k in ("tests", "sim", "lean"):
            c[k] += r[k]
        c["neither"] += not r["sim"] and not r["tests"]
    per_op = "\n".join(f"{k} & " + " & ".join(str(c[x]) for x in ("n", "tests", "sim", "neither", "lean")) + r" \\" for k, c in sorted(ops.items()))
    why = Counter(r["why"] for r in rows if r["why"])
    labels = read("data/survivors.json")["classes"]
    missed = "\n".join(f"{tex(labels[k])} & {n} \\\\" for k, n in why.most_common())
    clean = read("results/mutants/M000.sim.json")
    facts = {"rows": rows, "total": {**{k: total[k] for k in keys}, "lean_only": total["lean_only"]}, "places": data["places"], "by": dict(by), "why": dict(why),
             "median_s": {k: round(statistics.median(v)) for k, v in spent.items() if v}, "unmodified_is_clean": not clean["caught"]}
    return facts, small, per_op, missed


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    hist, hist_small, hist_big, hist_missed = history()
    loose, loose_small, loose_ops, loose_missed = loosened()
    newest, lean = read(f"results/versions/{NEWEST}.json"), read(f"results/conform/{NEWEST}.json")
    sat, holes, flaky, size = read("results/saturation.json"), read("results/holes.json"), read("results/flaky.json"), read("results/size.json")
    if lean["traces"]["rejected"] or not lean["table"]["ok"] or not loose["unmodified_is_clean"]:
        sys.exit("the unmodified version does not pass")
    rule1, sim, h, m = newest["rule1"], newest["explore"], hist["total"], loose["total"]
    every = [json.loads(p.read_text(encoding="utf-8")) for p in (ROOT / "results/versions").glob("*.json")]
    known = {k: v for k, v in sim["by_rule"].items()}
    n = {
        "SysCommits": size["commits"], "SysTests": size["tests"], "SysCoreLines": size["server_lines"], "SysWorkerLines": size["worker_lines"],
        "HistUniverse": hist["excluded"] + hist["commits"], "HistDefects": h["n"], "HistCommits": hist["commits"], "HistExcluded": hist["excluded"],
        "HistTests": h["tests"], "HistEnum": h["enum"], "HistSim": h["sim"], "HistEither": h["either"], "HistMissed": h["n"] - h["either"], "HistLean": h["lean"],
        "HistGivenCaught": hist["given_caught"], **{f"HistMiss{k.title().replace('_', '')}": hist["missed"].get(k, 0) for k in ("no_program", "outside", "scenario", "judge", "not_hit")},
        "HistAdded": hist["added_tests_fail"],
        "HistRuns": sum(sum(v["explore"]["runs"].values()) for v in every if "explore" in v), "HistVersions": len(every),
        "TabCells": rule1["table"]["cells"], "TabAllowed": rule1["table"]["allowed"], "GateCases": rule1["gate"]["cases"], "GateBad": rule1["gate"]["violations"],
        "ProgCases": rule1["program"]["cases"], "ProgBad": rule1["program"]["violations"], "AskShapes": rule1["program"]["read_only_cases"],
        "AskReached": rule1["program"]["read_only_reached_release"],
        "SimSingle": sim["runs"]["systematic"], "SimRandom": sim["runs"]["random"], "NewTwice": known.get("R2-deploy", 0), "NewMerged": known.get("R3-merged", 0),
        "NewStall": known.get("R3-stall", 0), "NewGood": known.get("R3-good", 0), "Holes": len(holes), "HolesReproduced": sum(x["reproduced"] for x in holes),
        "MutSites": loose["places"], "MutSample": m["n"], "MutTests": m["tests"], "MutSim": m["sim"], "MutBoth": m["both"], "MutOnlyTests": m["only_tests"],
        "MutOnlySim": m["only_sim"], "MutNeither": m["neither"], "MutEither": m["n"] - m["neither"], "MutLean": m["lean"], "MutLeanOnly": m["lean_only"], "MutUnsim": loose["why"].get("unsimulated", 0),
        "SatRuns": sat["large"]["runs"], "ConfTraces": lean["traces"]["traces"], "ConfSteps": lean["traces"]["steps"],
        "FlakySeeds": flaky["seeds"], "FlakyTwice": flaky["released_twice_when_one_look_is_not"], "FlakyCalm": flaky["released_twice_when_every_look_is_answered"],
    }
    text = {k: num(v) for k, v in n.items()}
    text |= {"MutTestsPct": pct(m["tests"], m["n"]), "MutSimPct": pct(m["sim"], m["n"]), "MutEitherPct": pct(m["n"] - m["neither"], m["n"]),
             "SatNew": f"{100 * sat['large']['new_share']:.1f}\\%", "SatFresh": f"{100 * sat['same_scale_fresh_seeds']['new_share']:.1f}\\%"}
    spent = loose.pop("median_s")                            # measured times differ from run to run, so they have files of their own
    times = {"TestsMedian": num(spent["tests"]), "SimCaughtMedian": num(spent["sim_caught"]), "SimCleanMedian": num(spent["sim_clean"])}
    files = {
        "times.tex": "".join(f"\\newcommand{{\\{k}}}{{{v}}}\n" for k, v in times.items()),
        "numbers.tex": "".join(f"\\newcommand{{\\{k}}}{{{v}}}\n" for k, v in text.items()),
        "history.tex": hist_small, "history_all.tex": hist_big, "history_missed.tex": hist_missed, "loosened.tex": loose_small, "loosened_ops.tex": loose_ops, "loosened_missed.tex": loose_missed,
    }
    # rows for tabular: no newline token may follow the last \\, or booktabs' rules complain
    outputs = {ROOT / "paper/generated" / k: "% generated by experiments/report.py\n" + v.rstrip("\n") + ("\n" if k in ("numbers.tex", "times.tex") else "%\n") for k, v in files.items()}
    plain = {k: v.replace("{,}", ",").replace("\\%", "%") for k, v in text.items()}
    outputs[ROOT / "docs/summary.zh.md"] = re.sub(r"\{\{(\w+)\}\}", lambda m: plain[m[1]], (ROOT / "docs/summary.zh.in.md").read_text(encoding="utf-8"))
    outputs[ROOT / "results/summary.json"] = json.dumps({"numbers": n, "history": hist, "loosened": loose}, ensure_ascii=False, indent=1) + "\n"
    stale = [p for p, v in outputs.items() if not p.exists() or p.read_text(encoding="utf-8") != v]
    if a.check:
        print("same as committed" if not stale else f"differs: {[str(p.relative_to(ROOT)) for p in stale]}")
        sys.exit(bool(stale))
    for p, v in outputs.items():
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(v, encoding="utf-8")
    print(json.dumps(n, indent=1))


if __name__ == "__main__":
    main()
