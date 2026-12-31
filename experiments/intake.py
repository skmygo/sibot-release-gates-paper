"""Rule R2-intake: the same user message (same client id) delivered twice must open one turn, not two.

Drives the real HTTP app of one version with that version's own fake engine (tests/conftest.py).  Two deliveries
overlap; which one runs next is decided by a seeded scheduler in front of every database call.

    python experiments/intake.py --src PATH [--seeds 40]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import sys
import tempfile
from pathlib import Path
from typing import Any


REPLY = {"type": "result", "text": "hi", "emotion": "neutral", "session_id": "s1", "cost_usd": None, "interrupted": False,
         "error": None, "reset_session": False}


def fixture(obj: Any) -> Any:
    for name in ("_get_wrapped_function", "__pytest_wrapped__"):
        got = getattr(obj, name, None)
        if got is not None:
            return got() if callable(got) else got.obj
    return obj


async def once(app: Any, engine: Any, db_cls: Any, seed: int, where: str, overlap: bool) -> dict[str, Any]:
    import httpx

    rng = random.Random(f"intake:{seed}:{where}:{overlap}")
    real = db_cls._run

    async def run(self: Any, fn: Any) -> Any:
        for _ in range(rng.randrange(6) if overlap else 0):
            await asyncio.sleep(0)
        return await real(self, fn)

    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://t") as http:
        body: dict[str, Any] = {"message": "hello", "client_id": f"c-{seed}"}
        if where == "existing":
            body["conversation_id"] = (await http.post("/api/conversations")).json()["id"]
        db_cls._run = run
        try:
            if overlap:
                engine.gate = asyncio.Event()
                posts = [asyncio.create_task(http.post("/api/chat", json=body)) for _ in range(2)]
                await asyncio.sleep(0.05)
                engine.gate.set()
                codes = [(await asyncio.wait_for(p, 10)).status_code for p in posts]
            else:
                codes = [(await asyncio.wait_for(http.post("/api/chat", json=body), 10)).status_code for _ in range(2)]
        finally:
            db_cls._run = real
        convs = (await http.get("/api/conversations")).json()
        said = 0
        for c in convs:
            said += sum(m["role"] == "user" for m in (await http.get(f"/api/conversations/{c['id']}/messages")).json())
    return {"conversations": len(convs), "messages": said, "turns": len(engine.calls), "codes": codes}


def check(src: Path, seeds: int) -> dict[str, Any]:
    sys.path.insert(0, str(src))
    from app.main import create_app
    from app.storage.db import Database
    from tests import conftest

    route = (src / "app/routes/chat.py").read_text(encoding="utf-8")
    if "client_id" not in route:
        return {"supported": False, "runs": 0, "found": []}
    found, runs = [], 0
    for seed in range(seeds):
        for where in ("new", "existing"):
            for overlap in (True, False):
                with tempfile.TemporaryDirectory() as tmp:
                    engine = conftest.FakeEngine([dict(REPLY)])
                    app = create_app(fixture(conftest.settings)(Path(tmp)), engine=engine)
                    out = asyncio.run(once(app, engine, Database, seed, where, overlap))
                runs += 1
                if out["conversations"] != 1 or out["messages"] != 1 or out["turns"] != 1:
                    found.append({"rule": "R2-intake", "seed": seed, "where": where, "overlap": overlap, **out})
    return {"supported": True, "runs": runs, "found": found}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--seeds", type=int, default=15)
    a = ap.parse_args()
    out = check(Path(a.src).resolve(), a.seeds)
    print(json.dumps({**out, "found": out["found"][:5], "violations": len(out["found"])}))


if __name__ == "__main__":
    main()
