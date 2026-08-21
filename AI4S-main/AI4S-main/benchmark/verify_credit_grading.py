"""
Verification script for carbon credit grading logic.
Tests 18 cases (5 Grade A, 5 Grade B, 5 Grade C, 3 Boundary) against
grade_credit_ci_based() using grading_baseline=600.0 (scenario average).
"""

import sys
import os

# Ensure project root is on path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from carbon_trust.credit.grading import grade_credit_ci_based

GRADING_BASELINE = 600.0
COAL_BASELINE = 852.5
SAVED_KG = 5.0

# 18 test cases: (name, ci_low, ci_high, expected_grade)
TEST_CASES = [
    # Grade A: mc_ci_high < grading_baseline (600)
    ("A1", 50,  200,  "A"),
    ("A2", 80,  300,  "A"),
    ("A3", 100, 400,  "A"),
    ("A4", 30,  500,  "A"),
    ("A5", 150, 590,  "A"),
    # Grade B: ci_mean < 600.0 but ci_high >= 600.0
    ("B1", 400, 700,  "B"),
    ("B2", 350, 750,  "B"),
    ("B3", 450, 680,  "B"),
    ("B4", 300, 800,  "B"),
    ("B5", 500, 650,  "B"),
    # Grade C: ci_mean >= 600.0
    ("C1", 600, 900,  "C"),
    ("C2", 650, 950,  "C"),
    ("C3", 580, 820,  "C"),
    ("C4", 700, 850,  "C"),
    ("C5", 620, 830,  "C"),
    # Boundary cases
    # BND1: ci_high == 600.0 exactly (NOT A since < required), ci_mean=500 < 600 → B
    ("BND1", 400, 600.0, "B"),
    # BND2: ci_mean == 600.0 exactly (NOT B since < required), → C
    ("BND2", 400, 800.0, "C"),
    # BND3: ci_high = 599.9 < 600.0 → A (just below threshold)
    ("BND3", 400, 599.9, "A"),
]

BOUNDARY_NAMES = {"BND1", "BND2", "BND3"}


def run_tests():
    header = f"{'Name':<6} {'ci_low':>8} {'ci_high':>8} {'ci_mean':>8} {'baseline':>9} {'Expected':>9} {'Actual':>7} {'Status':>6}"
    print(header)
    print("-" * len(header))

    total = len(TEST_CASES)
    correct = 0
    boundary_correct = 0
    boundary_total = len(BOUNDARY_NAMES)

    results = []
    for name, ci_low, ci_high, expected in TEST_CASES:
        result = grade_credit_ci_based(
            saved_kg=SAVED_KG,
            mc_ci_low=float(ci_low),
            mc_ci_high=float(ci_high),
            coal_baseline_intensity=COAL_BASELINE,
            grading_baseline=GRADING_BASELINE,
        )
        actual = result.grade
        ci_mean = (ci_low + ci_high) / 2.0
        match = actual == expected
        status = "PASS" if match else "FAIL"

        if match:
            correct += 1
            if name in BOUNDARY_NAMES:
                boundary_correct += 1

        row = (f"{name:<6} {ci_low:>8.1f} {ci_high:>8.1f} {ci_mean:>8.1f} "
               f"{GRADING_BASELINE:>9.1f} {expected:>9} {actual:>7} {status:>6}")
        print(row)
        results.append({
            "name": name,
            "ci_low": ci_low,
            "ci_high": ci_high,
            "ci_mean": ci_mean,
            "expected": expected,
            "actual": actual,
            "pass": match,
        })

    print()
    accuracy = correct / total
    print(f"Accuracy:              {correct}/{total} = {accuracy:.4f} ({accuracy*100:.1f}%)")
    print(f"Boundary cases:        {boundary_correct}/{boundary_total}")

    threshold_met = (accuracy >= 1.0) and (boundary_correct == boundary_total)
    verdict = "PASS" if threshold_met else "FAIL"
    print(f"Threshold met (100%):  {threshold_met}")
    print(f"Final verdict:         {verdict}")

    return {
        "results": results,
        "total": total,
        "correct": correct,
        "accuracy": accuracy,
        "boundary_correct": boundary_correct,
        "boundary_total": boundary_total,
        "threshold_met": threshold_met,
        "verdict": verdict,
    }


if __name__ == "__main__":
    data = run_tests()
    import json
    output = {
        "task": "V3-1",
        "status": data["verdict"],
        "accuracy": round(data["accuracy"], 6),
        "boundary_cases_correct": data["boundary_correct"],
        "threshold_met": data["threshold_met"],
        "report_path": "out/verification/credit_grading.md",
    }
    print()
    print("JSON result:")
    print(json.dumps(output, indent=2))
