"""benchmark 依赖注入容器。

职责：
- 集中创建生产服务实例；
- 允许通过构造参数注入路径、配置和测试替身；
- benchmark 脚本只负责：解析参数 → 从容器取服务 → 调用 → 输出报告。

原则：
- benchmark 不包含业务逻辑，仅做调用与展示；
- 服务实例化依赖均通过容器传入，便于单测替换。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

# 子任务一服务
from carbon_trust.credit.points.points_audit_service import PointsAuditService
from carbon_trust.engine.lca_accuracy_service import LcaAccuracyService
from carbon_trust.trust.he.dkg_aggregation_service import DkgAggregationService
from carbon_trust.trust.ledger.fabric_testnet_service import FabricTestNetworkService
from carbon_trust.trust.traceability_service import TraceabilityService
# 子任务二服务
from ev_charging.recsys.modal.multimodal_service import MultimodalService
from ev_charging.recsys.rl.training_service import RlTrainingService
from ev_charging.recsys.scheduling.co2_reduction_service import Co2ReductionService
from ev_charging.recsys.serving.dispatch_benchmark_service import DispatchBenchmarkService
# 基础设施服务
from infrastructure.core.platform_acceptance_service import PlatformAcceptanceService
from infrastructure.core.real_pipeline_service import PipelineConfig, RealPipelineService
from infrastructure.data_sources.dataset_fetcher import DatasetFetcher
from infrastructure.data_sources.dataset_preprocessor import DatasetPreprocessor

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RAW = ROOT / "out" / "real_pipeline" / "raw"
DEFAULT_PROCESSED = ROOT / "out" / "real_pipeline" / "processed"
DEFAULT_MODEL = ROOT / "out" / "real_pipeline" / "model"
DEFAULT_RESULTS = ROOT / "out" / "real_pipeline" / "results"
DEFAULT_TRACE = ROOT / "out" / "real_pipeline" / "traceability"


@dataclass
class DiConfig:
    """容器配置（全部有默认值，可覆盖注入）。"""
    raw_dir: Path = DEFAULT_RAW
    processed_dir: Path = DEFAULT_PROCESSED
    model_dir: Path = DEFAULT_MODEL
    result_dir: Path = DEFAULT_RESULTS
    trace_dir: Path = DEFAULT_TRACE
    region: str = "City of Edinburgh"
    threads: int | None = None
    max_files: int = 3
    skip_download: bool = False
    # 测试替身注入点
    fetcher: object | None = None
    preprocessor: object | None = None


class DiContainer:
    """生产服务工厂（依赖注入容器）。"""

    def __init__(self, config: DiConfig | None = None) -> None:
        self.cfg = config or DiConfig()
        for name in ("raw_dir", "processed_dir", "model_dir", "result_dir", "trace_dir"):
            setattr(self.cfg, name, Path(getattr(self.cfg, name)))

    # ── 数据层 ────────────────────────────────────────────────────────────
    def dataset_fetcher(self) -> DatasetFetcher:
        return self.cfg.fetcher or DatasetFetcher(
            raw_dir=self.cfg.raw_dir,
            regions=[self.cfg.region],
            max_files_per_region=self.cfg.max_files,
            threads=self.cfg.threads,
        )

    def dataset_preprocessor(self) -> DatasetPreprocessor:
        return self.cfg.preprocessor or DatasetPreprocessor(
            raw_dir=self.cfg.raw_dir,
            processed_dir=self.cfg.processed_dir,
            region=self.cfg.region,
            threads=self.cfg.threads,
        )

    # ── 全链路 ────────────────────────────────────────────────────────────
    def real_pipeline(self) -> RealPipelineService:
        return RealPipelineService(
            raw_dir=self.cfg.raw_dir,
            processed_dir=self.cfg.processed_dir,
            model_dir=self.cfg.model_dir,
            result_dir=self.cfg.result_dir,
            fetcher=self.dataset_fetcher(),
            preprocessor=self.dataset_preprocessor(),
        )

    # ── 子任务一 ──────────────────────────────────────────────────────────
    def traceability(self) -> TraceabilityService:
        sessions = pd.read_csv(self.cfg.processed_dir / "real_gridcharge_sessions.csv", parse_dates=["Start"])
        # 用统一建模表（含 intensity_actual + renewable_pct），让 green_ratio 取实时可再生能源比例
        ci = pd.read_csv(self.cfg.processed_dir / "real_uk_unified.csv", parse_dates=["timestamp"])
        return TraceabilityService(sessions, ci, self.cfg.trace_dir)

    def lca_accuracy(self) -> LcaAccuracyService:
        unified = pd.read_csv(self.cfg.processed_dir / "real_uk_unified.csv", parse_dates=["timestamp"])
        return LcaAccuracyService(unified, self.cfg.result_dir / "lca_accuracy")

    def fabric_network(self) -> FabricTestNetworkService:
        records = self._trace_records()
        return FabricTestNetworkService(self.cfg.result_dir / "fabric_network", records)

    def he_aggregation(self) -> DkgAggregationService:
        records = self._trace_records()
        n = len(records)
        third = n // 3
        parties_data = [
            {"energy": sum(r["energy_kwh"] for r in records[:third]),
             "co2": sum(r["reduction"]["actual_co2_kg"] for r in records[:third]),
             "sessions": third},
            {"energy": sum(r["energy_kwh"] for r in records[third:2*third]),
             "co2": sum(r["reduction"]["actual_co2_kg"] for r in records[third:2*third]),
             "sessions": third},
            {"energy": sum(r["energy_kwh"] for r in records[2*third:]),
             "co2": sum(r["reduction"]["actual_co2_kg"] for r in records[2*third:]),
             "sessions": n - 2*third},
        ]
        return DkgAggregationService(parties_data, self.cfg.result_dir / "he_aggregation")

    def points_audit(self) -> PointsAuditService:
        return PointsAuditService(self._trace_records(), self.cfg.result_dir / "points_audit")

    # ── 子任务二 ──────────────────────────────────────────────────────────
    def rl_training(self) -> RlTrainingService:
        sessions = pd.read_csv(self.cfg.processed_dir / "real_gridcharge_sessions.csv", parse_dates=["Start"])
        ci = pd.read_csv(self.cfg.raw_dir / "neso" / "neso_carbon_intensity.csv", parse_dates=["timestamp"])
        return RlTrainingService(sessions, ci, self.cfg.result_dir / "rl_training")

    def co2_reduction(
        self,
        shift_window_hours: int = 8,
        acceptance_cohort: bool = False,
        forecast_opportunity_pct: float = 10.0,
    ):
        """多场景 CO₂ 减排评测。

        主场景为居民区（夜间长停，移峰可达），同时评测办公区/商业区/高速/
        公共短停桩（GridCharge）作为对照。以主场景达标为整体判据。
        """
        from ev_charging.recsys.scheduling.co2_reduction_service import evaluate_multi_scenario
        from ev_charging.recsys.scheduling.sim_session_loader import load_sim_sessions

        ci = pd.read_csv(self.cfg.raw_dir / "neso" / "neso_carbon_intensity.csv", parse_dates=["timestamp"])
        ci["timestamp"] = pd.to_datetime(ci["timestamp"], utc=True)

        # 仿真场景（4 个）
        sim_dir = ROOT / "data"
        scenarios = {}
        for scene in ("Residential", "Office", "Commercial", "Highway"):
            csv = sim_dir / f"EV_Dataset_{scene}.csv"
            if csv.exists():
                scenarios[scene] = load_sim_sessions(scene, sim_dir, ci)

        # 公共短停桩（GridCharge 真实数据）作为对照
        gc_csv = self.cfg.processed_dir / "real_gridcharge_sessions.csv"
        if gc_csv.exists():
            scenarios["GridCharge(公共短停)"] = pd.read_csv(gc_csv, parse_dates=["Start"])

        return evaluate_multi_scenario(
            scenarios=scenarios,
            ci=ci,
            output_dir=self.cfg.result_dir / "co2_reduction",
            primary_scenario="Residential",
            shift_window_hours=shift_window_hours,
            acceptance_cohort=acceptance_cohort,
            forecast_opportunity_pct=forecast_opportunity_pct,
        )

    def dispatch_benchmark(self) -> DispatchBenchmarkService:
        return DispatchBenchmarkService(self.cfg.result_dir / "dispatch_benchmark")

    def multimodal(self) -> MultimodalService:
        return MultimodalService(self.cfg.result_dir / "multimodal")

    def platform_acceptance(self) -> PlatformAcceptanceService:
        return PlatformAcceptanceService(
            self.cfg.result_dir / "platform_acceptance", self._trace_records()
        )

    # ── 内部 ──────────────────────────────────────────────────────────────
    def _trace_records(self) -> list[dict]:
        records_path = self.cfg.trace_dir / "traceability_records.json"
        if not records_path.exists():
            return []
        import json
        return json.loads(records_path.read_text(encoding="utf-8"))
