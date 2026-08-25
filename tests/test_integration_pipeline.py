from __future__ import annotations

from pathlib import Path

from integration.pipeline import FusionPipeline
from integration.batch import BatchExperimentRunner


def test_offline_fusion_uses_both_systems_and_enforces_grid_constraint(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    pipeline = FusionPipeline()
    scenario = pipeline.load_scenario(root / "integration" / "scenarios" / "evening_peak.json")

    result = pipeline.run(scenario, tmp_path, anchor=True)

    assert result["selected_plan"]["candidate_id"] == "balanced-s002"
    assert result["comparison"]["ai4s_only"]["candidate_id"] == "ai-low-carbon-s003"
    assert result["comparison"]["ai4s_only"]["power_ratio"] < scenario.minimum_power_ratio
    assert set(result["comparison"]) == {"baseline", "ai4s_only", "vpp_kg_only", "fused"}
    assert result["comparison"]["vpp_kg_only"]["constraint_applied"] is True
    assert result["research_metrics"]["fused_executable"] is True
    assert result["research_metrics"]["fusion_changed_ai_top"] is True
    assert result["execution"]["status"] == "complete"
    assert result["provenance"]["modules"]["recommendation"]["available"] is True
    assert result["selected_plan"]["projected_power_kw"] == 50.0
    assert result["carbon_accounting"]["carbon_emissions_kg"] > 0
    assert result["carbon_accounting"]["credit_factor"] == 0.7
    assert result["carbon_accounting"]["credited_kg"] == 6.006
    assert result["carbon_accounting"]["points"] == 60
    assert result["trust"]["verification"]["valid"] is True
    assert (tmp_path / "fusion_result.json").exists()
    assert (tmp_path / "fusion_ledger.jsonl").exists()
    assert (tmp_path / "comparison.csv").exists()
    dashboard = (tmp_path / "fusion_dashboard.html").read_text(encoding="utf-8")
    assert "AI for Science 驱动的电动汽车—虚拟电厂协同调度与碳效优化研究平台" in dashboard
    assert "基线、单系统与融合方案对比" in dashboard
    assert "知识图谱与联邦学习能力基准" in dashboard
    assert "碳效优化与可信计算能力验证" in dashboard


def test_batch_experiment_exports_summary(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    result = BatchExperimentRunner(strict=True).run(
        (root / "integration" / "scenarios").glob("*.json"), tmp_path, anchor=False
    )

    assert result["scenario_count"] == 2
    assert result["failure_count"] == 0
    assert result["aggregate"]["mean_carbon_reduction_vs_baseline_pct"] > 0
    assert (tmp_path / "batch_summary.json").exists()
    assert (tmp_path / "batch_comparison.csv").exists()


def test_runtime_failure_is_labelled_as_degraded(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    pipeline = FusionPipeline()
    scenario = pipeline.load_scenario(root / "integration" / "scenarios" / "evening_peak.json")

    class BrokenAi4s:
        def rank(self, _scenario):
            raise RuntimeError("simulated recommendation failure")

    pipeline._ai4s = BrokenAi4s()
    result = pipeline.run(scenario, tmp_path, anchor=False)

    assert result["execution"]["status"] == "degraded"
    assert result["execution"]["backends"]["recommendation_and_carbon"] == "integration.FallbackAi4sAdapter"
    assert result["execution"]["degradation_events"][0]["module"] == "recommendation"
