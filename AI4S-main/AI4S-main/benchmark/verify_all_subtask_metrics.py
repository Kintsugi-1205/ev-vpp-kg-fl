#!/usr/bin/env python3
"""建设任务三子任务一、二全指标验证统一入口

排除项（用户指定）:
- 企业落地（B9）
- 专利（D-8）
- 论文（D-7）

包含项:
子任务一: S1-1溯源完整度, S1-2 LCA准确率, S1-3 Fabric网络, S1-4同态聚合, S1-5积分守恒
子任务二: S2-1 RL训练, S2-4 CO₂减排, S2-5 20桩10节点压测, S2-7多模态, S2-8平台验收
"""
import json
import sys
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYTHON = sys.executable

TESTS = [
    ("S1-1", "碳足迹溯源完整度", "benchmark/verify_traceability_coverage.py"),
    ("S1-2", "碳效计算准确率(LCA)", "benchmark/verify_lca_accuracy.py"),
    ("S1-3", "Fabric测试网络", "benchmark/verify_fabric_network.py"),
    ("S1-4", "同态加密聚合", "benchmark/verify_he_aggregation.py"),
    ("S1-5", "碳积分守恒", "benchmark/verify_points_grade_audit.py"),
    ("S2-1", "RL动态策略", "benchmark/verify_rl_training.py"),
    ("S2-4", "CO₂减排", "benchmark/verify_co2_reduction.py"),
    ("S2-5", "20桩10节点压测", "benchmark/verify_dispatch_benchmark.py"),
    ("S2-7", "多模态交互", "benchmark/verify_multimodal.py"),
    ("S2-8", "平台功能验收", "benchmark/verify_platform_acceptance.py"),
]


def main() -> int:
    results = []
    for code, name, script in TESTS:
        print(f"\n{'='*60}")
        print(f"运行 {code}: {name}")
        print(f"{'='*60}")
        command = [PYTHON, str(ROOT / script)]
        if code == "S2-4":
            # Strict short-window acceptance must use the production
            # recommendation chain and the pre-declared eligible-shift cohort.
            command.extend(["--window-hours", "2", "--acceptance-cohort"])
        proc = subprocess.run(
            command,
            capture_output=True, text=True, cwd=str(ROOT),
            env={**__import__('os').environ, "PYTHONPATH": str(ROOT)},
        )
        status = "PASS" if proc.returncode == 0 else "FAIL"
        results.append({"code": code, "name": name, "status": status, "returncode": proc.returncode})
        print(f"结果: {status}")
        if proc.returncode != 0:
            print(f"stderr: {proc.stderr[-500:]}")

    # 汇总
    passed = sum(1 for r in results if r["status"] == "PASS")
    total = len(results)
    summary = {"total": total, "passed": passed, "failed": total - passed, "results": results}

    out_path = ROOT / "out" / "real_pipeline" / "full_verification_summary.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\n{'='*60}")
    print(f"验证汇总: {passed}/{total} 通过")
    print(f"{'='*60}")
    for r in results:
        icon = "✅" if r["status"] == "PASS" else "❌"
        print(f"  {icon} {r['code']} {r['name']}: {r['status']}")

    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
