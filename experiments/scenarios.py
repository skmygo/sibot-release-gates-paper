"""The scenarios every version and every mutant is run through.  The same list for all of them."""

from __future__ import annotations

import random

from sim import ItemSpec, Scenario

I = ItemSpec


def two(**kw: str) -> list[ItemSpec]:
    return [I(**kw), I(at=30.0, **kw)]


# Systematic part: one cooperative run of each, then one fault at every possible point.
BASE = [
    Scenario("push-one", "push", [I()]),
    Scenario("push-self", "push", [I()], self_hosted=True, build_s=90.0),
    Scenario("push-bad", "push", [I(tag="bad")]),
    Scenario("push-self-bad", "push", [I(tag="bad")], self_hosted=True, build_s=90.0),
    Scenario("push-two", "push", two(), build_s=150.0),
    Scenario("script-one", "script", [I()]),
    Scenario("script-bad", "script", [I(tag="bad")]),
    Scenario("script-status", "script-status", [I()]),
    Scenario("script-plan", "script", [I(kind="plan", plan=[{"key": "a"}, {"key": "b"}])]),
    Scenario("script-plan-bad", "script", [I(kind="plan", plan=[{"key": "a", "tag": "bad"}, {"key": "b", "deps": ["a"]}])]),
    Scenario("script-chain-ask", "script", [I(kind="plan", plan=[{"key": "a"}, {"key": "b", "kind": "ask", "deps": ["a"]}])]),
    Scenario("merge-only", "none", [I(delivery="merge")]),
    Scenario("flawed", "push", [I(tag="flawed")]),
    Scenario("ask-ops", "push", [I(kind="ask"), I(kind="ops", repo=None)]),
]


def draw(seed: int, machines: int | None = None) -> Scenario:
    """Random part: everything a scenario can vary, drawn from one seed."""
    rng = random.Random(f"scenario:{seed}")
    how = rng.choice(("push", "push", "script", "script", "script-status", "none"))
    cooperative = rng.random() < 0.5
    tags = ("good", "good", "good", "bad", "flawed")
    count = machines or rng.randint(1, 4)

    def item(at: float) -> ItemSpec:
        kind = rng.choice(("change", "change", "change", "plan", "plan", "ops", "ask"))
        needs = {"machine": f"m{rng.randint(1, count)}"} if rng.random() < 0.15 else None
        if kind == "plan":
            keys = "abc"[: rng.randint(1, 3)]
            plan = []
            for i, key in enumerate(keys):
                child = {"key": key, "kind": rng.choice(("change", "change", "change", "ask", "ops")), "tag": rng.choice(tags),
                         "deps": [keys[i - 1]] if i and rng.random() < 0.5 else []}
                if rng.random() < 0.15:
                    child["needs"] = {"machine": f"m{rng.randint(1, count)}"}
                plan.append(child)
            return I(kind="plan", plan=plan, at=at, needs=needs)
        delivery = "merge" if how == "none" and kind == "change" else rng.choice((None, None, None, "merge", "pr")) if kind == "change" else None
        return I(kind=kind, tag=rng.choice(tags), delivery=delivery, at=at, needs=needs)

    items = [item(rng.uniform(0, 300) if i else 0.0) for i in range(rng.randint(1, 3))]
    return Scenario(f"random-{seed}", how, items, machines=count, slots=rng.choice((1, 1, 2)), self_hosted=how == "push" and rng.random() < 0.4,
                    build_s=rng.choice((20.0, 60.0, 200.0, 400.0)), cooperative=cooperative, noise=0.0 if cooperative and rng.random() < 0.5 else 0.12)
