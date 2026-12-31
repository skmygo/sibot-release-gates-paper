"""What did the project's own tests say?

For every fix: (a) the full test suite of the version before the fix, on that version;
(b) the test files the fix changed, taken from the fixed version and run on the code before it.
Failures in (b) that are not failures in (a) are the tests written together with the fix.

    python experiments/own_tests.py [--jobs 4]
Writes results/own_tests.json.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from versions import PYTHON, ROOT, export, git, history, sha

SUITE_LIMIT_S = 900        # it takes about one minute
LINE = re.compile(r"^(FAILED|ERROR) (\S+)")


def suite(src: Path, files: list[str] | None = None, workers: int = 4) -> dict:
    """Runs in a private copy: a suite may write next to its sources."""
    with tempfile.TemporaryDirectory(dir=ROOT / ".cache") as tmp:
        work = Path(tmp) / "src"
        shutil.copytree(src, work, symlinks=True, ignore=shutil.ignore_patterns("__pycache__"))
        env = {**os.environ, "HOME": tmp, "PYTHONDONTWRITEBYTECODE": "1"}
        subprocess.run(["git", "init", "-q"], cwd=work, env=env, check=True)
        started = time.monotonic()
        args = [PYTHON, "-m", "pytest", "-q", "--full", "-n", str(workers), "-p", "no:cacheprovider", "--timeout=300", *(files or [])]
        if "pytest_timeout" not in subprocess.run([PYTHON, "-c", "import importlib.util as u; print([n for n in ('pytest_timeout',) if u.find_spec(n)])"], capture_output=True, text=True).stdout:
            args.remove("--timeout=300")
        if "--full" not in (work / "tests/conftest.py").read_text(encoding="utf-8"):
            args.remove("--full")
        run = subprocess.Popen(args, cwd=work, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
        try:
            out, err = run.communicate(timeout=SUITE_LIMIT_S)
        except subprocess.TimeoutExpired:                    # the whole group: pytest's own workers would go on
            os.killpg(run.pid, signal.SIGKILL)
            run.communicate()
            return {"tail": "did not finish", "failed": [], "exit": 124, "wall_s": round(time.monotonic() - started, 1)}
        bad = sorted({m[2] for line in out.splitlines() if (m := LINE.match(line))})
        tail = out.strip().splitlines()[-1] if out.strip() else err[-300:]
        return {"tail": tail, "failed": bad, "exit": run.returncode, "wall_s": round(time.monotonic() - started, 1)}


def one(fix: str) -> dict:
    before, after = export(fix + "~1"), export(fix)
    own = suite(before)
    if own["failed"]:                                        # once more, alone: a test that is only slow under load is no failure
        own["again"] = suite(before, own["failed"], workers=1)
    changed = [f for f in git("diff", "--name-only", "--diff-filter=AM", f"{fix}~1", fix, "--", "tests").split()]
    with tempfile.TemporaryDirectory(dir=ROOT / ".cache") as tmp:
        mixed = Path(tmp) / "mixed"
        shutil.copytree(before, mixed, symlinks=True, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.rmtree(mixed / "tests")
        shutil.copytree(after / "tests", mixed / "tests", ignore=shutil.ignore_patterns("__pycache__"))
        files = [f for f in changed if Path(f).name.startswith("test_")]
        added = suite(mixed, files) if files else {"tail": "the fix changed no test", "failed": [], "exit": 0, "wall_s": 0}
    print(fix, "|", own["tail"], "|", added["tail"], flush=True)
    return {"before": sha(fix + "~1"), "own": own, "fix_tests": added}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--only")
    a = ap.parse_args()
    path = ROOT / "results/own_tests.json"
    out = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    fixes = a.only.split(",") if a.only else list(dict.fromkeys(d["fix"] for d in history()["included"]))
    fixes = [f for f in fixes if f not in out]
    with ThreadPoolExecutor(a.jobs) as pool:
        for fix, res in zip(fixes, pool.map(one, fixes)):
            out[fix] = res
            path.write_text(json.dumps(out, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
