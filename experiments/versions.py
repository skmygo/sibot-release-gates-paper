"""Exports versions of the studied system from its git repository (read only) into the local cache."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = Path(os.environ.get("SUT_REPO", ROOT / ".cache/si_bot"))
PYTHON = os.environ.get("SUT_PYTHON", str(REPO / ".venv/bin/python"))
CACHE = ROOT / ".cache/versions"


def git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True, check=True).stdout


def sha(ref: str) -> str:
    return git("rev-parse", "--short=7", ref).strip()


def export(ref: str) -> Path:
    short = sha(ref)
    out = CACHE / short
    if not (out / "app").exists():
        out.mkdir(parents=True, exist_ok=True)
        archive = subprocess.run(["git", "-C", str(REPO), "archive", short], capture_output=True, check=True).stdout
        subprocess.run(["tar", "-x", "-C", str(out)], input=archive, check=True)
    return out


def history() -> dict:
    return json.loads((ROOT / "data/history.json").read_text(encoding="utf-8"))


def has_manager(ref: str) -> bool:
    return (export(ref) / "app/work/manager.py").exists()
