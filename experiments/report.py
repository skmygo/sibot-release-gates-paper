"""Turns the raw results into every number and table of the paper.

    python experiments/report.py [--check]
Writes paper/generated/*.tex, docs/summary.zh.md and results/summary.json; --check only compares with the files that are there.
Reads files of this repository only, so it runs without the studied system.
Also stops if a cited work does not say how much of it was read (paper/refs.bib, data/reading.json).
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

sys.path.insert(0, str(Path(__file__).resolve().parent))
from conform import RANDOM  # noqa: E402
from conform import SINGLES as CONFORM_SINGLES  # noqa: E402
from loosen import RANDOM_SEEDS, SINGLES  # noqa: E402
from own_tests import SUITE_LIMIT_S  # noqa: E402
from saturation_batches import ARMS, BATCHES, BUDGETS, THRESHOLD, judge  # noqa: E402
from scenarios import BASE  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RULES = ("R1", "R2", "R3")
PARTS = {"rules": "Transition table, storage gate", "loop": "Work loop", "fleet": "Dispatching to workers",
         "worker": "Worker routines", "intake": "Message intake"}
NEWEST = "df05677"
READ = {"RefsFull": "Read in full", "RefsPart": "Read in part", "RefsAbstract": "Abstract only"}
LEVEL = {"RefsFull": "full", "RefsPart": "part", "RefsAbstract": "abstract"}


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


OVERLAP, SECOND = ("look", "watch"), ("settle run",)         # two release routines on one machine; a second open run of one item


def refusals() -> dict[str, dict[str, Any]]:
    """For every version before or after a historical fix: how many runs the model refused, by the kind of the refused event."""
    cause, out = read("results/cause.json"), {}
    for p in sorted((ROOT / "results/conform").glob("*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        if p.stem[0] == "M":
            continue
        fixed = Counter(re.sub(r" \d+", "", event) for _, event in d.get("traces", {}).get("where", []))
        same = ROOT / f"results/same_runs/{p.stem}.json"
        s = json.loads(same.read_text(encoding="utf-8")) if same.exists() else None
        if (s is None) != ("traces" not in d):
            sys.exit(f"{p.stem}: recorded runs on one side only")
        if s:
            ran = read(f"results/versions/{p.stem}.json")["explore"]["runs"]
            if s["random"] != ran["random"] or s["single"] not in (0, ran["systematic"]):
                sys.exit(f"{p.stem}: the model did not see the runs of the simulation")
            second, two = set(s["refused"].get("settle run", [])), set(s["two_open_runs"])
            if not second <= two or two - second - {n for ns in s["refused"].values() for n in ns}:
                sys.exit(f"{p.stem}: the plain check for two open runs and the model do not flag the same runs")
        seeds = Counter({k: sum(n.startswith("seed-") for n in ns) for k, ns in s["refused"].items()}) if s else Counter()
        out[p.stem] = {"table": d["table"]["ok"], "ran": s is not None, "fixed": fixed, "seeds": seeds, "every": Counter({k: len(ns) for k, ns in s["refused"].items()}) if s else Counter()}
        for group, counts in (("fixed", fixed), ("same", out[p.stem]["every"])):
            why = cause["versions"].get(p.stem, {}).get(group, {})
            if {k: c["refused"] for k, c in why.items()} != dict(counts):
                sys.exit(f"{p.stem}: results/cause.json belongs to other runs")
            for k, c in why.items():
                said = {"look": "the machine is in another release routine", "watch": "the machine is in another release routine",
                        "settle run": "the item has an open run already", "abandon": "nobody had the item for a minute, then the periodic pass took it up"}.get(k)
                if c.get(said) != c["refused"] or (k == "settle run" and c["accepted with the line of D29"] != c["refused"]):
                    sys.exit(f"{p.stem}: {k} is refused for a reason the paper does not give")
    order = cause["oldest first"]
    for kinds, fix in ((OVERLAP, "6ad1b09"), (SECOND, "53cb139")):     # D11, D29
        if any(out[v][g][k] for v in [*order[order.index(fix):], NEWEST] for g in ("fixed", "every") for k in kinds):
            sys.exit(f"{kinds}: still refused after {fix}")
    return out


def shown(claim: dict[str, Any], before: dict[str, Any], after: dict[str, Any], group: str) -> bool:
    """The model refused runs of the listed kinds before the fix and none after it, or the table no longer compiled."""
    if not before["table"] and after["table"]:
        return True
    kinds = claim.get("lean_kinds", ())
    return any(before[group][k] for k in kinds) and not any(after[g][k] for g in ("fixed", "seeds") for k in kinds)


def history() -> tuple[dict[str, Any], str, str, str, str]:
    data, own, claims, case = read("data/history.json"), read("results/own_tests.json"), read("data/attribution.json")["defects"], read("results/attribution.json")
    lean = refusals()
    rows, by_rule, pairs = [], {r: Counter() for r in RULES}, []
    for d in data["included"]:
        o, claim = own[d["fix"]], claims[d["id"]]
        tests = bool((o["own"].get("again") or o["own"])["failed"])
        layer = claim["case"]["layer"] if claim.get("case") and case[d["id"]]["shows"] else None
        if claim.get("case") and not case[d["id"]]["shows"]:
            sys.exit(f"{d['id']}: the stored run does not show the defect")
        enum, sim = layer in ("table", "gate", "program"), layer in ("intake", "single", "random")
        before, after = lean[o["before"]], lean[d["fix"]]
        counted, added = claim.get("lean", False), claim.get("lean", False) or claim.get("lean_added", False)
        if (counted and not shown(claim, before, after, "fixed")) or (added and not shown(claim, before, after, "every")):
            sys.exit(f"{d['id']}: the refused runs do not show what data/attribution.json says")
        flagged = not before["table"] or bool(before["fixed"] or before["every"])
        row = {"id": d["id"], "rule": d["rule"], "what": d["what"], "given": d["id"] in data["given"], "tests": tests, "enum": enum, "sim": sim,
               "lean": counted, "lean_added": added, "flagged_fixed": not before["table"] or bool(before["fixed"]), "flagged": flagged, "missed": None if layer else claim["missed"], "added_test_fails": o["fix_tests"]["exit"] not in (0, None)}
        rows.append(row)
        if flagged:
            def pair(group: str, kinds: tuple[str, ...]) -> str:
                return " $\\to$ ".join(str(sum(side[group][k] for k in kinds)) for side in (before, after))
            left = {k for g in ("fixed", "seeds") for k, n in after[g].items() if n}       # refusals() has checked which defect is behind each kind
            why = "yes" if counted else "yes, in the added runs only" if added else "no: " + claim.get("lean_note", "still refused after the fix" if left else "the refused runs show D29")
            cells = [pair(g, k) for k in (OVERLAP, SECOND) for g in ("fixed", "seeds")] if before["ran"] else [r"\multicolumn{4}{c}{the exported table does not compile}"]
            pairs.append(f"{d['id']} & " + " & ".join(cells) + f" & {why} \\\\")
        c = by_rule[d["rule"][:2]]
        c["n"] += 1
        for k in ("tests", "enum", "sim", "lean", "lean_added"):
            c[k] += row[k]
        c["either"] += enum or sim
        c["added_only"] += added and not (enum or sim or tests)
    total = sum(by_rule.values(), Counter())
    keys = ("n", "tests", "enum", "sim", "either", "lean", "lean_added")
    small = "\n".join(f"{name} & " + " & ".join(str(c[k]) for k in keys) + r" \\" for name, c in by_rule.items())
    small += "\n\\midrule\nAll & " + " & ".join(str(total[k]) for k in keys) + r" \\"
    mark = {True: r"$\bullet$", False: "--"}
    big = "\n".join(f"{r['id']}{'*' if r['given'] else ''} & {r['rule']} & {tex(r['what'])} & {mark[r['tests']]} & {mark[r['enum']]} & {mark[r['sim']]} & {mark[r['lean']] if r['lean'] == r['lean_added'] else '$' + chr(92) + 'circ$'} \\\\"
                    for r in rows)
    facts = {"rows": rows, "total": {k: total[k] for k in keys}, "commits": len({c for d in data["included"] for c in (d["fix"], *d.get("also", ()))}),
             "excluded": sum(len(v.split()) if isinstance(v, str) else len(v) for v in data["excluded"].values()),
             "given": sum(r["given"] for r in rows), "given_caught": sum(r["given"] and (r["enum"] or r["sim"]) for r in rows),
             "added_tests_fail": sum(r["added_test_fails"] for r in rows)}
    old = {v: x for v, x in lean.items() if v != NEWEST}
    sums = {g: {k: sum(x[g][e] for x in old.values() for e in kinds) for k, kinds in (("overlap", OVERLAP), ("second", SECOND), ("abandon", ("abandon",)))} for g in ("fixed", "every")}
    pair = {d["id"]: (lean[own[d["fix"]]["before"]], lean[d["fix"]]) for d in data["included"]}
    facts["lean"] = {"flagged_fixed": sum(r["flagged_fixed"] for r in rows), "flagged": sum(r["flagged"] for r in rows), "added_only": total["added_only"],
                     "refused": sums, "versions": sum(x["ran"] for x in old.values()), "added": [r["id"] for r in rows if r["lean_added"] and not r["lean"]],
                     "D29": [pair["D29"][0]["every"]["settle run"], pair["D29"][1]["every"]["settle run"]], "D09": [[s[g]["settle run"] for s in pair["D09"]] for g in ("fixed", "seeds")]}
    labels, why = read("data/attribution.json")["classes"], Counter(r["missed"] for r in rows if r["missed"])
    facts["missed"] = dict(why)
    missed = "\n".join(f"{tex(labels[k])} & {', '.join(r['id'] for r in rows if r['missed'] == k)} & {why[k]} \\\\" for k in labels)
    if facts["commits"] + facts["excluded"] != data["universe"]["commits"]:
        sys.exit("some commit is neither included nor excluded")
    return facts, small, big, missed, "\n".join(pairs)


def loosened() -> tuple[dict[str, Any], str, str, str]:
    data, judged = read("data/mutants.json"), read("data/survivors.json")["why"]
    parts: dict[str, Counter[str]] = {k: Counter() for k in PARTS}
    rows, added, by, spent = [], [], Counter(), {"tests": [], "sim_caught": [], "sim_clean": []}
    for m in data["mutants"]:
        sim, tests, lean = (read(f"results/mutants/{m['id']}.sim.json"), read(f"results/mutants/{m['id']}.tests.json"), read(f"results/conform/{m['id']}.json"))
        seen = (not lean["table"]["ok"]) or bool(lean.get("traces", {}).get("rejected"))
        if not tests["caught"] and not sim["caught"]:        # the model has also seen every run that the simulation judged
            same = read(f"results/same_runs/{m['id']}.json")
            if same["traces"] != sim["runs"]:
                sys.exit(f"{m['id']}: the model did not see the runs of the simulation")
            added.append(same)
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
    facts = {"rows": rows, "total": {**{k: total[k] for k in keys}, "lean_only": total["lean_only"]}, "places": data["places"],
             "added": {"versions": len(added), "runs": sum(s["traces"] for s in added), "refused_versions": sum(bool(s["rejected"]) for s in added)}, "by": dict(by), "why": dict(why),
             "median_s": {k: round(statistics.median(v)) for k, v in spent.items() if v}, "unmodified_is_clean": not clean["caught"]}
    return facts, small, per_op, missed


def counterexamples() -> str:
    source = (ROOT / "lean/Gate/Counterexamples.lean").read_text(encoding="utf-8")

    def events(text: str) -> str:
        out = []
        for part in re.findall(r"merged|again \d+|\[[^\]]*\]", text):
            out += [e.strip().lstrip(".").replace("(.", "(") for e in re.split(r",\s+", part[1:-1])] if part[0] == "[" else [part]
        return ", ".join(f"\\mbox{{\\code{{{e}}}}}" for e in out)

    found = {"Merged": re.search(r"def merged : List Event := (.*)", source)[1], "Again": re.search(r"def again .*? := (.*)", source)[1]}
    found |= {k.title(): body for k, body in re.findall(r"(?s)theorem needs_(\w+) :.*?⟨(.*?), by decide⟩", source)}
    if list(found) != ["Merged", "Again", "Checks", "Pinned", "Contained", "Truthful"]:
        sys.exit(f"lean/Gate/Counterexamples.lean: unexpected definitions {list(found)}")
    return "".join(f"\\newcommand{{\\Example{k}}}{{{events(v)}}}\n" for k, v in found.items())


def signed(x: float) -> str:
    return f"{x:.2f}".replace("-", "$-$")


def saturation() -> tuple[dict[str, str], str]:
    data, old = read("results/saturation_batches.json"), read("results/saturation.json")
    summary = judge(data["batches"])
    if summary != data["summary"] or data["threshold"] != THRESHOLD or set(summary["by_runs"]) != {str(n) for n in BUDGETS}:
        sys.exit("results/saturation_batches.json: the summary does not follow from the batches")
    rows, by = [], judge(data["batches"], 12)["by_runs"]
    for n, r in by.items():
        rows.append(f"{num(int(n))} & {r['control_share']:.1f} & {r['large_share']:.1f} & {signed(r['excess'])} & {signed(r['low'])} to {signed(r['high'])} & {signed(r['sd'])} & "
                    f"{signed(r['min'])} to {signed(r['max'])} & {r['above_threshold']} & {r['verdict']} \\\\")
    if {r["verdict"] for r in by.values()} != {"does not fire"} or min(r["low"] for r in by.values()) <= 0:
        sys.exit("the paper says that the corrected T3 does not fire for any number of runs and that the excess is above zero")
    main, first = by[str(old["large"]["runs"])], {k: old[k]["new"] / old[k]["states"] for k in ("same_scale_fresh_seeds", "large")}
    text = {"SatBatches": num(BATCHES), "SatConfidence": "95\\%", "SatBatchRuns": num(BATCHES * len(ARMS) * BUDGETS[-1]), "SatRunsMin": num(BUDGETS[0]), "SatRunsMax": num(BUDGETS[-1]),
            "SatOldExcess": f"{100 * (first['large'] - first['same_scale_fresh_seeds']):.2f}"}
    text |= {f"SatExcess{k.title()}": f"{signed(main[v])}" for k, v in (("", "excess"), ("low", "low"), ("high", "high"), ("min", "min"), ("max", "max"))}
    text |= {"SatExcessAbove": num(main["above_threshold"]), "SatExcessLeast": f"{min(r['excess'] for r in by.values()):.2f}", "SatExcessMost": f"{max(r['excess'] for r in by.values()):.2f}",
             "SatExcessTop": f"{max(r['high'] for r in by.values()):.2f}", "SatControlFirst": f"{by[str(BUDGETS[0])]['control_share']:.1f}\\%", "SatControlLast": f"{by[str(BUDGETS[-1])]['control_share']:.1f}\\%"}
    return text, "\n".join(rows)


def reading() -> dict[str, int]:
    """How much of each cited work was read.  The note of every entry in paper/refs.bib has to say it and agree with data/reading.json; every entry has to be cited."""
    entries = dict(re.findall(r"(?s)@\w+\{([^,\s]+),(.*?)\n\}", (ROOT / "paper/refs.bib").read_text(encoding="utf-8")))
    cited = {k.strip() for p in (ROOT / "paper").glob("*.tex") for group in re.findall(r"\\cite\w*\{([^}]*)\}", p.read_text(encoding="utf-8")) for k in group.split(",")}
    if cited != set(entries):
        sys.exit(f"cited and listed works differ: {sorted(cited ^ set(entries))}")
    record = read("data/reading.json")["works"]
    if set(record) != set(entries):
        sys.exit(f"data/reading.json and paper/refs.bib list different works: {sorted(set(record) ^ set(entries))}")
    counts = dict.fromkeys(READ, 0)
    for key, body in entries.items():
        note = re.search(r"(?s)\bnote\s*=\s*\{(.*?)\},?\n", body + "\n")
        said = [k for k, phrase in READ.items() if note and phrase in note[1]]
        if len(said) != 1:
            sys.exit(f"paper/refs.bib: the note of {key} has to say exactly one of {list(READ.values())}")
        if LEVEL[said[0]] != record[key]["read"]:
            sys.exit(f"{key}: paper/refs.bib says {READ[said[0]]!r}, data/reading.json says {record[key]['read']!r}")
        counts[said[0]] += 1
    return counts


def typed() -> list[str]:
    """Numbers typed into the text of the paper.  Results belong into generated/numbers.tex; the 5% are part of the criterion."""
    out = []
    for p in sorted((ROOT / "paper").glob("*.tex")):
        text = p.read_text(encoding="utf-8").split("\\begin{document}")[-1]
        text = re.sub(r"\\begin\{tikzpicture\}.*?\\end\{tikzpicture\}", "", text, flags=re.S)
        text = re.sub(r"(?m)(?<!\\)%.*$", "", text)
        text = re.sub(r"\\(?:cite\w*|ref|label|input|tablerows|code|setlength\{\\\w+\}|vspace)\{[^}]*\}|p\{[^}]*\}", "", text)
        for m in re.finditer(r"(?<![\w.])\d(?:[\d.]|\{,\}\d|,\d)*(?:\\%)?", text):
            if (m[0].endswith("%") or len(re.sub(r"\D", "", m[0])) > 1) and m[0] != r"5\%":
                out.append(f"{p.name}: {text[max(m.start() - 30, 0):m.end() + 20]!r}")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    hist, hist_small, hist_big, hist_missed, hist_lean = history()
    loose, loose_small, loose_ops, loose_missed = loosened()
    newest, lean = read(f"results/versions/{NEWEST}.json"), read(f"results/conform/{NEWEST}.json")
    same = read(f"results/same_runs/{NEWEST}.json")
    sat, holes, flaky, size = read("results/saturation.json"), read("results/holes.json"), read("results/flaky.json"), read("results/size.json")
    if lean["traces"]["rejected"] or same["rejected"] or not lean["table"]["ok"] or not loose["unmodified_is_clean"]:
        sys.exit("the unmodified version does not pass")
    rule1, sim, h, m = newest["rule1"], newest["explore"], hist["total"], loose["total"]
    every = [json.loads(p.read_text(encoding="utf-8")) for p in (ROOT / "results/versions").glob("*.json")]
    known = {k: v for k, v in sim["by_rule"].items()}
    n = {
        "SysCommits": size["commits"], "SysTests": size["tests"], "SysCoreLines": size["server_lines"], "SysWorkerLines": size["worker_lines"],
        "HistUniverse": hist["excluded"] + hist["commits"], "HistDefects": h["n"], "HistCommits": hist["commits"], "HistExcluded": hist["excluded"],
        "HistTests": h["tests"], "HistEnum": h["enum"], "HistSim": h["sim"], "HistEither": h["either"], "HistMissed": h["n"] - h["either"], "HistLean": h["lean"],
        "HistLeanAdded": h["lean_added"], "HistLeanAddedOnly": hist["lean"]["added_only"], "OldFlagged": hist["lean"]["flagged_fixed"], "OldFlaggedAdded": hist["lean"]["flagged"],
        "OldVersions": hist["lean"]["versions"], **{f"Old{g}{k.title()}": hist["lean"]["refused"][x][k] for g, x in (("Fixed", "fixed"), ("Added", "every")) for k in ("overlap", "second", "abandon")},
        "OrphanBefore": hist["lean"]["D29"][0], "OrphanAfter": hist["lean"]["D29"][1],
        **{f"LostRelease{g}{s}": hist["lean"]["D09"][i][j] for i, g in enumerate(("Fixed", "Added")) for j, s in enumerate(("Before", "After"))},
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
        "MutAddedRuns": loose["added"]["runs"], "MutAddedRefused": loose["added"]["refused_versions"], "SameTraces": same["traces"], "SameSteps": same["steps"],
        "SatRuns": sat["large"]["runs"], "FixedScenarios": len(BASE), "LooseSeeds": RANDOM_SEEDS, "LooseSingles": SINGLES, "SuiteMinutes": SUITE_LIMIT_S // 60,
        "ConfSeeds": RANDOM, "ConfSingles": CONFORM_SINGLES, "ModelLines": len((ROOT / "lean/Gate/Model.lean").read_text(encoding="utf-8").splitlines()),
         "ConfTraces": lean["traces"]["traces"], "ConfSteps": lean["traces"]["steps"],
        "FlakySeeds": flaky["seeds"], "FlakyTwice": flaky["released_twice_when_one_look_is_not"], "FlakyCalm": flaky["released_twice_when_every_look_is_answered"],
    }
    text = {k: num(v) for k, v in n.items()}
    text |= {"MutTestsPct": pct(m["tests"], m["n"]), "MutSimPct": pct(m["sim"], m["n"]), "MutEitherPct": pct(m["n"] - m["neither"], m["n"]),
             "SatNew": f"{100 * sat['large']['new_share']:.1f}\\%", "SatFresh": f"{100 * sat['same_scale_fresh_seeds']['new_share']:.1f}\\%"}
    batches, sat_rows = saturation()
    text |= batches
    read_how = reading()                                     # not a result of an experiment, so not in results/summary.json
    text |= {k: num(v) for k, v in {"RefsCited": sum(read_how.values()), **read_how}.items()}
    spent = loose.pop("median_s")                            # measured times differ from run to run, so they have files of their own
    times = {"TestsMedian": num(spent["tests"]), "SimCaughtMedian": num(spent["sim_caught"]), "SimCleanMedian": num(spent["sim_clean"])}
    files = {
        "times.tex": "".join(f"\\newcommand{{\\{k}}}{{{v}}}\n" for k, v in times.items()),
        "numbers.tex": "".join(f"\\newcommand{{\\{k}}}{{{v}}}\n" for k, v in text.items()),
        "history.tex": hist_small, "history_all.tex": hist_big, "history_missed.tex": hist_missed, "history_lean.tex": hist_lean, "loosened.tex": loose_small, "loosened_ops.tex": loose_ops, "loosened_missed.tex": loose_missed,
        "counterexamples.tex": counterexamples(), "saturation.tex": sat_rows,
    }
    # rows for tabular: no newline token may follow the last \\, or booktabs' rules complain
    outputs = {ROOT / "paper/generated" / k: "% generated by experiments/report.py\n" + v.rstrip("\n") + ("\n" if k in ("numbers.tex", "times.tex", "counterexamples.tex") else "%\n") for k, v in files.items()}
    plain = {k: v.replace("{,}", ",").replace("\\%", "%").replace("$-$", "-") for k, v in text.items()}
    outputs[ROOT / "docs/summary.zh.md"] = re.sub(r"\{\{(\w+)\}\}", lambda m: plain[m[1]], (ROOT / "docs/summary.zh.in.md").read_text(encoding="utf-8"))
    outputs[ROOT / "results/summary.json"] = json.dumps({"numbers": n, "history": hist, "loosened": loose}, ensure_ascii=False, indent=1) + "\n"
    if by_hand := typed():
        sys.exit("numbers typed into the paper:\n" + "\n".join(by_hand))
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
