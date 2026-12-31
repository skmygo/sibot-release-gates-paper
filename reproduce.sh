#!/usr/bin/env bash
# Repeats the experiments and rebuilds every number, every table and the PDF.
#
#   ./reproduce.sh          everything, from nothing (about five and a half hours with 24 processes); compares with the committed results at the end
#   ./reproduce.sh quick    a fixed sample against the committed results (minutes)
#   ./reproduce.sh paper    only tables and PDF from the committed results; needs no access to the studied system
#
# The studied system is private.  Either .cache/sut is a checkout of it with its virtual environment, or SUT_SOURCE is
# something `git clone` understands.  JOBS limits the number of processes (default 20).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
MODE=${1:-all}
JOBS=${JOBS:-20}
SUT_COMMIT=df05677
export PATH="$HOME/.elan/bin:$PATH" PYTHONDONTWRITEBYTECODE=1
export SUT_REPO="${SUT_REPO:-$PWD/.cache/sut}"
export SUT_PYTHON="${SUT_PYTHON:-$SUT_REPO/.venv/bin/python}"
step() { printf '\n== %s  %s\n' "$(date +%H:%M:%S)" "$*"; }

setup() {
  mkdir -p .cache
  if [ ! -e "$SUT_REPO/.git" ]; then
    git clone --quiet "${SUT_SOURCE:?set SUT_SOURCE to the studied system}" "$SUT_REPO"
    git -C "$SUT_REPO" checkout --quiet "$SUT_COMMIT"
  fi
  [ -x "$SUT_PYTHON" ] || (cd "$SUT_REPO" && uv sync --frozen --quiet)
  python3 -c 'import sys; sys.path.insert(0, "experiments"); from versions import export; export("'"$SUT_COMMIT"'")'
}

lean() {
  step "Lean: build, axioms, forbidden words"
  lake build
  lake env lean lean/Axioms.lean | tee .cache/axioms.txt
  python3 experiments/axioms.py .cache/axioms.txt
}

paper() {
  step "tables and PDF"
  python3 experiments/report.py "$@"
  local tectonic; tectonic=$(command -v tectonic || true)
  if [ -z "$tectonic" ]; then experiments/get_tectonic.sh; tectonic=.cache/tectonic/tectonic; fi
  "$tectonic" -X compile --keep-logs --outdir .cache paper/main.tex 2>&1 | grep -v '^note: downloading' | tee .cache/tex.txt
  if grep -qiE 'undefined (citation|reference|control)|citation .* undefined|reference .* undefined' .cache/main.log .cache/tex.txt; then
    echo 'missing citation or reference'; exit 1
  fi
  cp .cache/main.pdf paper/main.pdf
}

case "$MODE" in
paper)
  paper ;;
quick)
  setup; lean
  step "a fixed sample against the committed results"
  "$SUT_PYTHON" experiments/quick.py --jobs "$JOBS" ;;
all)
  setup
  rm -rf .cache/committed; mv results .cache/committed; mkdir results
  SRC=.cache/versions/$SUT_COMMIT
  lean
  step "every historical version: enumeration and simulation"; "$SUT_PYTHON" experiments/replay.py --jobs "$JOBS"
  step "criterion T3"; "$SUT_PYTHON" experiments/saturation.py --src "$SRC" --jobs "$JOBS"
  step "criterion T3 as corrected after review"; "$SUT_PYTHON" experiments/saturation_batches.py --src "$SRC" --jobs "$JOBS"
  step "open holes"; "$SUT_PYTHON" experiments/holes.py --src "$SRC" --out results/holes.json
  "$SUT_PYTHON" experiments/flaky.py --src "$SRC" --seeds 50 --out results/flaky.json
  step "every historical defect: the project's tests"; python3 experiments/own_tests.py --jobs $((JOBS / 5 + 1))
  step "loosened versions: the project's tests"; "$SUT_PYTHON" experiments/loosen.py tests --jobs $((JOBS / 5 + 1))
  step "loosened versions: enumeration and simulation"; "$SUT_PYTHON" experiments/loosen.py sim --jobs "$JOBS"
  step "Lean against every version and every loosened version"; python3 experiments/conform.py --jobs "$JOBS"
  step "why Lean refuses runs of old versions"; "$SUT_PYTHON" experiments/cause.py --jobs $((JOBS / 2))
  step "historical defects: the run that shows each one"; python3 experiments/attribute.py --jobs "$JOBS"
  python3 experiments/size.py
  step "compare with the committed results"; python3 experiments/compare.py .cache/committed results
  paper ;;
*)
  sed -n '2,10p' "$0"; exit 2 ;;
esac
step "done"
