#!/usr/bin/env python3
"""Static audit for benchmark -> production-code binding.

This is intentionally conservative: it flags acceptance-related benchmark
scripts that directly instantiate production primitives instead of calling the
production service/DI entry point.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BENCHMARK = ROOT / "benchmark"

ACCEPTANCE_SCRIPTS = {
    "verify_carbon_improvement.py": {
        "required": [],
        "forbidden": ["ChargingOptimizer", "CandidatePlan"],
        "severity": "HIGH",
        "deprecated": True,
    },
    "verify_cost_savings.py": {
        "required": [],
        "forbidden": ["ChargingOptimizer", "CandidatePlan"],
        "severity": "HIGH",
        "deprecated": True,
    },
    "verify_co2_reduction.py": {
        "required": ["benchmark.di_container", "co2_reduction"],
        "forbidden": [],
        "severity": "OK",
        "deprecated": False,
    },
}

DIRECT_PRIMITIVE_BENCHMARKS = {
    "verify_pareto_validity.py": "unit/property benchmark for optimizer Pareto behavior",
    "perf_micro_bench.py": "performance benchmark for production primitives",
    "verify_rl_baseline.py": "RL algorithm comparison, not product KPI acceptance",
}


def imports_and_calls(path: Path) -> tuple[set[str], set[str]]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    imports: set[str] = set()
    calls: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imports.add(node.module)
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                calls.add(node.func.id)
            elif isinstance(node.func, ast.Attribute):
                calls.add(node.func.attr)
    return imports, calls


def main() -> int:
    findings = []
    for filename, rule in ACCEPTANCE_SCRIPTS.items():
        path = BENCHMARK / filename
        imports, calls = imports_and_calls(path)
        missing = [x for x in rule["required"] if not any(x in i for i in imports | calls)]
        forbidden = [x for x in rule["forbidden"] if x in calls]
        if rule["deprecated"]:
            status = "DEPRECATED"
        else:
            status = "PASS" if not missing and not forbidden else "FAIL"
        findings.append({
            "script": filename,
            "severity": rule["severity"],
            "status": status,
            "deprecated": rule["deprecated"],
            "missing_required_binding": missing,
            "direct_production_primitive_calls": forbidden,
        })

    for filename, purpose in DIRECT_PRIMITIVE_BENCHMARKS.items():
        findings.append({
            "script": filename,
            "severity": "INFO",
            "status": "ALLOWED_NON_ACCEPTANCE",
            "deprecated": False,
            "purpose": purpose,
        })

    failed = [f for f in findings if f["status"] == "FAIL"]
    result = {
        "status": "PASS" if not failed else "FAIL",
        "formal_acceptance_entrypoint": "benchmark/verify_co2_reduction.py",
        "findings": findings,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
