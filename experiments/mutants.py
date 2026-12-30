"""Generates modifications that loosen the rules.  The functions, the operators and the sample are fixed here,
before any of them is run.

    python experiments/mutants.py [--src PATH] [--out data/mutants.json]

Functions: the ones that decide whether a run is accepted, handed out, repeated, merged, released or rolled back.
Operators, each applied at every place where it fits:
  guard   a guard clause (`if ...: return/raise/continue`, no else) never fires
  and     one operand of an `and` is dropped (the condition is met more easily)
  or      one operand of an `or` in a guard clause is dropped (the guard fires less often)
  member  one element of a literal set or tuple tested with `in` / `not in` is dropped
  sql     one `AND ...` of a WHERE clause is dropped
  call    a statement that only calls a method (an event, a mark, a heartbeat) is dropped; logging and notes excluded
  table   an entry is added to the item table, or dropped from the kind guard or the verification sets
"""

from __future__ import annotations

import argparse
import ast
import json
import random
import re
from collections import Counter
from pathlib import Path
from typing import Any, Iterator

from versions import ROOT, export

SEED = 279
SAMPLE = {"rules": 30, "loop": 50, "fleet": 30, "worker": 20, "intake": 10}
TARGETS: dict[str, dict[str, str]] = {
    "rules": {
        "app/work/machine.py": "step_item step_run",
        "app/work/store.py": "_last_owner_run _verified create_item_tx create_run_tx transition_tx override_tx",
    },
    "loop": {
        "app/work/manager.py": "_contradiction _verdict _gap_reason will_merge delivery_for fresh shipped after_deploy look_live "
        "live_report not_looked delivered recheck nothing_new left_out new_pr shipped_by_hand unshipped current held not_passed "
        "continue_ merge guard owner_report op_result guarded verifier_report gap passed deploy_due reverted run_interrupted "
        "lease_expired orphan dep_cancelled user_answer resume _apply_tx _merged_tx _merges_tx _deploys_due _deploy_due_tx "
        "_follow_tx _after _process step _drain answer_with _answered tick",
    },
    "fleet": {
        "app/work/scheduler.py": "fits could_take has_checkout hosts_service _pins blocked_by deploys deploying _problem next_for",
        "app/fleet/service.py": "_dispatchable next _claim fn _unclaim _owned_run deploying_run _comeback_tx beat _outcome report "
        "sweep _sweep_tx",
        "app/work/model.py": "_replace_checks _own_checks _plan parse",
    },
    "worker": {
        "worker/sibot_worker.py": "op_merge_pr ready _merge_pr probe contains_commit health_check wait_healthy wait_live guard_tree "
        "run_deploy op_deploy_guard _deploy_guard run_op",
    },
    "intake": {"app/chat/service.py": "accepting begin", "app/routes/chat.py": "chat"},
}
JUMPS = (ast.Return, ast.Raise, ast.Continue)
QUIET = {"note", "trail", "trail_tx", "info", "debug", "warning", "error", "exception", "log", "append", "add_steer", "notes_tx"}
SQL_AND = re.compile(r"\s+AND\s+(?:[^()'\"]|\([^()]*\)|'[^']*')+?(?=\s+AND\s|\s+OR\s|\s+ORDER\s|\s+LIMIT\s|\s+GROUP\s|\)|$)")


class Source:
    def __init__(self, path: Path) -> None:
        self.data = path.read_bytes()
        self.starts = [0]
        for line in self.data.splitlines(keepends=True):
            self.starts.append(self.starts[-1] + len(line))
        self.tree = ast.parse(self.data)

    def span(self, node: ast.AST) -> tuple[int, int]:
        return self.starts[node.lineno - 1] + node.col_offset, self.starts[node.end_lineno - 1] + node.end_col_offset  # type: ignore[attr-defined]

    def text(self, node: ast.AST) -> str:
        a, b = self.span(node)
        return self.data[a:b].decode()


def _boolop(src: Source, node: ast.BoolOp, drop: int) -> str:
    word = " and " if isinstance(node.op, ast.And) else " or "
    left = [f"({src.text(v)})" for i, v in enumerate(node.values) if i != drop]
    return "(" + word.join(left) + ")"


def sites(src: Source, fn: ast.AST) -> Iterator[tuple[str, ast.AST, str]]:
    guards = [n for n in ast.walk(fn) if isinstance(n, ast.If) and not n.orelse and isinstance(n.body[-1], JUMPS)]
    for n in guards:
        yield "guard", n.test, "False"
    in_guard = {id(x) for g in guards for x in ast.walk(g.test)}
    for n in ast.walk(fn):
        if isinstance(n, ast.BoolOp) and isinstance(n.op, ast.And):
            for i in range(len(n.values)):
                yield "and", n, _boolop(src, n, i)
        elif isinstance(n, ast.BoolOp) and id(n) in in_guard:
            for i in range(len(n.values)):
                yield "or", n, _boolop(src, n, i)
        elif isinstance(n, ast.Compare) and isinstance(n.ops[0], (ast.In, ast.NotIn)) and isinstance(n.comparators[0], (ast.Set, ast.Tuple)):
            box = n.comparators[0]
            for i in range(len(box.elts)):
                rest = [src.text(e) for j, e in enumerate(box.elts) if j != i]
                if rest:
                    yield "member", box, "(" + ", ".join(rest) + ",)"
        elif isinstance(n, ast.Constant) and isinstance(n.value, str) and " AND " in n.value:
            try:
                raw = src.text(n)
            except (AttributeError, UnicodeDecodeError):
                continue
            for m in SQL_AND.finditer(raw):
                yield "sql", n, raw[: m.start()] + raw[m.end():]
        elif isinstance(n, ast.Expr):
            call = n.value.value if isinstance(n.value, ast.Await) else n.value
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr not in QUIET:
                yield "call", n, "pass"


def table_sites(src: Source) -> Iterator[tuple[str, ast.AST, str]]:
    space: dict[str, Any] = {}
    exec(compile(src.tree, "machine", "exec"), space)  # noqa: S102  (the file under study: plain data and two functions)
    table, final = space["ITEM_TRANSITIONS"], space["ITEM_FINAL"]
    states = sorted({s for s, _ in table} | set(table.values()))
    for n in ast.walk(src.tree):
        name = n.target.id if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name) else (
            n.targets[0].id if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name) else None)
        if name == "ITEM_TRANSITIONS":
            body = src.text(n.value)  # type: ignore[union-attr]
            for event in sorted({e for _, e in table}):
                for target in sorted({t for (_, e), t in table.items() if e == event}):
                    for state in states:
                        if (state, event) not in table and state not in final and state != target:
                            yield "table", n.value, body[:-1] + f"    ({state!r}, {event!r}): {target!r},\n}}"  # type: ignore[union-attr]
        elif name == "KIND_GUARD":
            for i, key in enumerate(n.value.keys):  # type: ignore[union-attr]
                pairs = [f"{src.text(k)}: {src.text(v)}" for j, (k, v) in enumerate(zip(n.value.keys, n.value.values)) if j != i]  # type: ignore[union-attr]
                yield "table", n.value, "{" + ", ".join(pairs) + "}"  # type: ignore[union-attr]
        elif name in ("VERIFY_KINDS", "VERIFY_GATED"):
            box = n.value.args[0]  # type: ignore[union-attr]
            for i in range(len(box.elts)):
                yield "table", box, "{" + ", ".join(src.text(e) for j, e in enumerate(box.elts) if j != i) + "}"


def generate(root: Path) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for layer, files in TARGETS.items():
        for file, names in files.items():
            src = Source(root / file)
            wanted, seen = set(names.split()), set()
            found: list[tuple[str, str, ast.AST, str]] = []
            if file.endswith("machine.py"):
                found += [("(table)", *s) for s in table_sites(src)]
            for fn in ast.walk(src.tree):
                if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn.name in wanted:
                    seen.add(fn.name)
                    found += [(fn.name, *s) for s in sites(src, fn)]
            assert seen == wanted, (file, wanted - seen)
            done = set()
            for name, op, node, new in found:
                a, b = src.span(node)
                if (a, b, new) in done:      # nested functions are walked twice
                    continue
                done.add((a, b, new))
                try:
                    compile(src.data[:a] + new.encode() + src.data[b:], file, "exec")
                except SyntaxError:
                    continue
                out.append({"layer": layer, "file": file, "function": name, "op": op, "line": node.lineno,  # type: ignore[attr-defined]
                            "span": [a, b], "new": new})
    return out


def sample(everything: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The same share for every operator within a layer, as far as it has enough places."""
    rng = random.Random(SEED)
    out = []
    for layer, count in SAMPLE.items():
        piles: dict[str, list[dict[str, Any]]] = {}
        for m in everything:
            if m["layer"] == layer:
                piles.setdefault(m["op"], []).append(m)
        for pile in piles.values():
            rng.shuffle(pile)
        picked: list[dict[str, Any]] = []
        while len(picked) < count and any(piles.values()):
            for op in sorted(piles):
                if piles[op] and len(picked) < count:
                    picked.append(piles[op].pop())
        out += sorted(picked, key=lambda m: (m["file"], m["span"], m["new"]))
    return [{"id": f"M{i:03}", **m} for i, m in enumerate(out, 1)]


def apply(mutant: dict[str, Any], root: Path) -> None:
    path = root / mutant["file"]
    data = path.read_bytes()
    a, b = mutant["span"]
    path.write_bytes(data[:a] + mutant["new"].encode() + data[b:])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=None)
    ap.add_argument("--out", default=str(ROOT / "data/mutants.json"))
    a = ap.parse_args()
    everything = generate(Path(a.src) if a.src else export("df05677"))
    chosen = sample(everything)
    places = Counter((m["layer"], m["op"]) for m in everything)
    picked = Counter((m["layer"], m["op"]) for m in chosen)
    # The replacement text quotes the studied system's private source, so only a digest is published.
    from hashlib import sha256
    public = [{**{k: v for k, v in m.items() if k != "new"}, "new_sha256": sha256(m["new"].encode()).hexdigest()[:16]} for m in chosen]
    Path(a.out).write_text(json.dumps({
        "base": "df05677", "seed": SEED, "places": len(everything),
        "strata": [{"layer": k[0], "op": k[1], "places": n, "sampled": picked[k]} for k, n in sorted(places.items())],
        "mutants": public}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(len(everything), len(chosen), dict(Counter(m["layer"] for m in chosen)))


if __name__ == "__main__":
    main()
