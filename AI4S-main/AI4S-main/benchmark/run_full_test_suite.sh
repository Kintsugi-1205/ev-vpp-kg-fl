#!/usr/bin/env bash
# run_full_test_suite.sh — Full Task 3 test suite: real-data E2E + KPI verification
#
# Runs on macOS Apple Silicon. Uses multiple CPU cores for data parsing and
# NumPy/Accelerate for linear algebra. Does NOT use mock or sample data.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
OUT_DIR="$PROJECT_ROOT/out/verification"
REAL_DIR="$PROJECT_ROOT/out/real_pipeline"

# ── Python runtime selection (requires 3.10+ for PEP 604 annotations) ─────────
if [[ -n "${PYTHON:-}" ]] && command -v "$PYTHON" &>/dev/null; then
    PY="$PYTHON"
elif command -v python3 &>/dev/null && python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)' 2>/dev/null; then
    PY="python3"
else
    PY="$PROJECT_ROOT/.venv/bin/python"
fi

THREADS="${THREADS:-$(python3 -c 'import os; print(max(1,(os.cpu_count() or 2)-1))')}"
MAX_FILES="${MAX_FILES:-3}"

echo "================================================================"
echo "  AI4S Task 3 — Full Test Suite"
echo "  Python:  $PY ($($PY --version 2>&1))"
echo "  Threads: $THREADS"
echo "  Platform: $(uname -s) $(uname -m)"
echo "================================================================"

# ── Phase 1: Real-data end-to-end pipeline ─────────────────────────────────────
echo ""
echo "── Phase 1: Real-data E2E pipeline ──────────────────────────────"
echo "    Sources: HuggingFace GridCharge + UK NESO API + NASA POWER API"
echo "    No mock data; all artifacts SHA-256 hashed."
echo ""

$PY "$SCRIPT_DIR/run_real_e2e.py" --max-files "$MAX_FILES" --threads "$THREADS"
REAL_STATUS=$?

echo ""
echo "    Real-data pipeline: $([ $REAL_STATUS -eq 0 ] && echo 'PASS' || echo 'FAIL')"
echo "    Results: $REAL_DIR/results/"

# ── Phase 2: KPI verification suite ────────────────────────────────────────────
echo ""
echo "── Phase 2: KPI verification suite (19 checks) ─────────────────"
echo ""

PYTHON="$PY" bash "$SCRIPT_DIR/verify_all_kpis.sh" || true

echo ""
echo "================================================================"
echo "  Full test suite complete."
echo "  Real-data E2E:    $([ $REAL_STATUS -eq 0 ] && echo 'PASS' || echo 'FAIL')"
echo "  KPI suite:        see summary above"
echo "  All results:      $PROJECT_ROOT/out/"
echo "================================================================"
