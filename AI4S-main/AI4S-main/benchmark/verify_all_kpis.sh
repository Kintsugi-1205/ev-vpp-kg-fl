#!/usr/bin/env bash
# verify_all_kpis.sh — One-shot KPI verification for AI4S VPP-EV project
# Runs all verification scripts and key pytest suites, prints PASS/FAIL summary.
# Exit code: 0 if all pass, 1 if any fail.

set -euo pipefail

# ── Paths ──────────────────────────────────────────────────────────────────────
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

# Prefer a Python runtime that supports PEP 604 annotations (str | None).
# The project codebase requires Python 3.10+; the local .venv may still be 3.9.
if [[ -n "${PYTHON:-}" ]] && command -v "$PYTHON" &>/dev/null; then
    VENV_PYTHON="$PYTHON"
elif command -v python3 &>/dev/null && python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)' 2>/dev/null; then
    VENV_PYTHON="python3"
else
    VENV_PYTHON="$PROJECT_ROOT/.venv/bin/python"
fi

OUT_DIR="$PROJECT_ROOT/out/verification"
TIMEOUT_SECS=60

# ── macOS compatibility: use gtimeout if available, else skip timeout ──────────
if command -v gtimeout &>/dev/null; then
    TIMEOUT_CMD="gtimeout"
elif command -v timeout &>/dev/null; then
    TIMEOUT_CMD="timeout"
else
    TIMEOUT_CMD=""
fi

# ── Bootstrap ──────────────────────────────────────────────────────────────────
mkdir -p "$OUT_DIR"

# ── Colour helpers (graceful degradation) ─────────────────────────────────────
if [[ -t 1 ]]; then
    GREEN='\033[0;32m'
    RED='\033[0;31m'
    YELLOW='\033[1;33m'
    BOLD='\033[1m'
    RESET='\033[0m'
else
    GREEN='' RED='' YELLOW='' BOLD='' RESET=''
fi

# ── Tracking ───────────────────────────────────────────────────────────────────
PASS_COUNT=0
FAIL_COUNT=0
declare -a RESULTS=()   # "PASS|label" or "FAIL|label"

# ── Helper: run one check ──────────────────────────────────────────────────────
run_check() {
    local label="$1"
    shift
    local log_file="$OUT_DIR/$(echo "$label" | tr ' /' '__').log"

    printf "  %-52s " "$label"

    if [[ -n "$TIMEOUT_CMD" ]]; then
        run_result=0
        "$TIMEOUT_CMD" "$TIMEOUT_SECS" "$@" >"$log_file" 2>&1 || run_result=$?
    else
        run_result=0
        "$@" >"$log_file" 2>&1 || run_result=$?
    fi

    if [[ $run_result -eq 0 ]]; then
        echo -e "${GREEN}PASS${RESET}"
        PASS_COUNT=$(( PASS_COUNT + 1 ))
        RESULTS+=("PASS|$label")
    else
        local exit_code=$run_result
        if [[ $exit_code -eq 124 ]]; then
            echo -e "${RED}FAIL (timeout ${TIMEOUT_SECS}s)${RESET}"
        else
            echo -e "${RED}FAIL (exit $exit_code)${RESET}"
        fi
        FAIL_COUNT=$(( FAIL_COUNT + 1 ))
        RESULTS+=("FAIL|$label")
        # Print last 5 lines of log on failure for quick diagnosis
        if [[ -s "$log_file" ]]; then
            sed 's/^/    | /' "$log_file" | tail -5
        fi
    fi
}

# ── Run pytest suite ──────────────────────────────────────────────────────────
run_pytest() {
    local label="$1"
    local test_file="$2"
    run_check "$label" \
        "$VENV_PYTHON" -m pytest "$PROJECT_ROOT/tests/$test_file" \
        -q --tb=short --no-header
}

# ── Header ─────────────────────────────────────────────────────────────────────
echo ""
echo -e "${BOLD}╔══════════════════════════════════════════════════════════════╗${RESET}"
echo -e "${BOLD}║          AI4S VPP-EV KPI Verification Suite                  ║${RESET}"
echo -e "${BOLD}╚══════════════════════════════════════════════════════════════╝${RESET}"
echo ""
echo "  Project root : $PROJECT_ROOT"
echo "  Python       : $VENV_PYTHON"
echo "  Output dir   : $OUT_DIR"
echo "  Timeout      : ${TIMEOUT_SECS}s per check"
echo ""

# ══════════════════════════════════════════════════════════════════════════════
echo -e "${BOLD}── Section 1: Verification Scripts ──────────────────────────────${RESET}"
echo ""

run_check "EM Baseline Comparison" \
    "$VENV_PYTHON" "$SCRIPT_DIR/verify_em_baseline.py"

run_check "MC Convergence" \
    "$VENV_PYTHON" "$SCRIPT_DIR/verify_mc_convergence.py"

run_check "Blockchain Security" \
    "$VENV_PYTHON" "$SCRIPT_DIR/verify_blockchain_security.py"

run_check "Forecast Accuracy" \
    "$VENV_PYTHON" "$SCRIPT_DIR/verify_forecast_accuracy.py"

run_check "EMA Convergence" \
    "$VENV_PYTHON" "$SCRIPT_DIR/verify_ema_convergence.py"

run_check "v3.3 Double-Counting" \
    "$VENV_PYTHON" "$SCRIPT_DIR/verify_double_counting_v3.py"

run_check "Points Conservation" \
    "$VENV_PYTHON" "$SCRIPT_DIR/verify_points_conservation.py"

run_check "Credit Grading" \
    "$VENV_PYTHON" "$SCRIPT_DIR/verify_credit_grading.py"

run_check "S2-4 CO2 Reduction (production chain, 2h cohort)" \
    "$VENV_PYTHON" "$SCRIPT_DIR/verify_co2_reduction.py" \
    --window-hours 2 --acceptance-cohort

run_check "SHAP Explainability" \
    "$VENV_PYTHON" "$SCRIPT_DIR/verify_shap_explainability.py"

run_check "ZK Soundness" \
    "$VENV_PYTHON" "$SCRIPT_DIR/verify_zk_soundness.py"

echo ""

# ══════════════════════════════════════════════════════════════════════════════
echo -e "${BOLD}── Section 2: Pytest Suites ─────────────────────────────────────${RESET}"
echo ""

run_pytest "pytest: test_task3_e2e"       "test_task3_e2e.py"
run_pytest "pytest: test_block_ledger"    "test_block_ledger.py"
run_pytest "pytest: test_merkle"          "test_merkle.py"
run_pytest "pytest: test_zk_assertion"    "test_zk_assertion.py"
run_pytest "pytest: test_points_service"  "test_points_service.py"

echo ""

# ══════════════════════════════════════════════════════════════════════════════
TOTAL=$(( PASS_COUNT + FAIL_COUNT ))

echo -e "${BOLD}╔══════════════════════════════════════════════════════════════╗${RESET}"
echo -e "${BOLD}║                     SUMMARY                                  ║${RESET}"
echo -e "${BOLD}╠══════════════════════════════════════════════════════════════╣${RESET}"
printf "${BOLD}║${RESET}  %-20s %5s / %-5s                         ${BOLD}║${RESET}\n" \
       "Total checks:" "$PASS_COUNT" "$TOTAL"

for entry in "${RESULTS[@]}"; do
    status="${entry%%|*}"
    label="${entry#*|}"
    if [[ "$status" == "PASS" ]]; then
        colour="$GREEN"
    else
        colour="$RED"
    fi
    printf "${BOLD}║${RESET}  ${colour}%-4s${RESET}  %-52s ${BOLD}║${RESET}\n" "$status" "$label"
done

echo -e "${BOLD}╚══════════════════════════════════════════════════════════════╝${RESET}"
echo ""

if [[ $FAIL_COUNT -eq 0 ]]; then
    echo -e "${GREEN}${BOLD}All $TOTAL checks PASSED.${RESET}"
    echo ""
    exit 0
else
    echo -e "${RED}${BOLD}$FAIL_COUNT of $TOTAL checks FAILED. See logs in $OUT_DIR${RESET}"
    echo ""
    exit 1
fi
