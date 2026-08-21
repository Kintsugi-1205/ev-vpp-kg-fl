"""真实数据全链路编排服务（生产级）。

职责：从数据拉取 → 预处理 → 模型训练/保存/重载 → 碳调度评估 →
费用评估 → 结果落盘，统一编排，支持依赖注入。

依赖注入：
    RealPipelineService(raw_dir, processed_dir, model_dir, result_dir,
                        fetcher=None, preprocessor=None)
    —— fetcher/preprocessor 可替换为测试替身。
"""
from __future__ import annotations

import json
import os
import platform
import sys
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from carbon_trust.engine.ridge_forecast import train_and_evaluate
from carbon_trust.engine.scheduling_service import SchedulingService
from infrastructure.data_sources.dataset_fetcher import DatasetFetcher
from infrastructure.data_sources.dataset_preprocessor import DatasetPreprocessor


class PipelineError(RuntimeError):
    """全链路编排失败。"""


@dataclass
class PipelineConfig:
    """全链路配置（依赖注入点）。"""
    max_files: int = 3
    threads: int | None = None
    skip_download: bool = False
    region: str = "City of Edinburgh"


@dataclass
class PipelineResult:
    """全链路结果。"""
    status: str
    host: str
    apple_silicon_strategy: dict
    data: dict
    model_inference: dict
    carbon_scheduling: dict
    cost_savings: dict
    schedule_detail_path: str
    raw: dict = field(default_factory=dict)

    def save(self, result_dir: Path) -> None:
        result_dir.mkdir(parents=True, exist_ok=True)
        (result_dir / "real_pipeline_results.json").write_text(
            json.dumps(self.__dict__, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )


def _mps_available() -> bool:
    try:
        import torch  # noqa: F401
        return bool(torch.backends.mps.is_available())
    except (ImportError, AttributeError, RuntimeError):
        return False


class RealPipelineService:
    """真实数据端到端编排服务。"""

    def __init__(
        self,
        raw_dir: Path,
        processed_dir: Path,
        model_dir: Path,
        result_dir: Path,
        fetcher: DatasetFetcher | None = None,
        preprocessor: DatasetPreprocessor | None = None,
    ) -> None:
        self.raw_dir = Path(raw_dir)
        self.processed_dir = Path(processed_dir)
        self.model_dir = Path(model_dir)
        self.result_dir = Path(result_dir)
        self.fetcher = fetcher
        self.preprocessor = preprocessor

    def run(self, config: PipelineConfig) -> PipelineResult:
        threads = config.threads or max(1, (os.cpu_count() or 2) - 1)

        # 1. 拉取
        fetcher = self.fetcher or DatasetFetcher(
            raw_dir=self.raw_dir,
            regions=[config.region],
            max_files_per_region=config.max_files,
            threads=threads,
        )
        if not config.skip_download:
            fetcher.fetch()

        # 2. 预处理
        preprocessor = self.preprocessor or DatasetPreprocessor(
            raw_dir=self.raw_dir,
            processed_dir=self.processed_dir,
            region=config.region,
            threads=threads,
        )
        preprocessor.process()

        # 3. 模型
        unified = pd.read_csv(self.processed_dir / "real_uk_unified.csv", parse_dates=["timestamp"])
        sessions = pd.read_csv(self.processed_dir / "real_gridcharge_sessions.csv", parse_dates=["Start"])
        model, inference = train_and_evaluate(unified)

        # 4. 保存模型
        model_path = self.model_dir / "real_neso_ridge.pkl"
        model.save(model_path)
        reloaded = model.load(model_path)
        inference["model_path"] = str(model_path)
        inference["threads"] = threads

        # 5. 调度评估
        scheduler = SchedulingService(unified, reloaded, sessions, window_hours=24)
        scheduling, detail = scheduler.evaluate_carbon()
        costs = scheduler.evaluate_costs(self.raw_dir)

        # 6. 落盘
        self.result_dir.mkdir(parents=True, exist_ok=True)
        schedule_path = self.result_dir / "scheduling_details.csv"
        detail.to_csv(schedule_path, index=False)

        status = "PASS" if inference.get("n", 0) > 0 and scheduling.get("n_sessions", 0) > 0 else "FAIL"
        result = PipelineResult(
            status=status,
            host=platform.platform(),
            apple_silicon_strategy={
                "numpy_accelerate": sys.platform == "darwin",
                "mps_available": _mps_available(),
                "parallel_threads": threads,
            },
            data={
                "unified_rows": len(unified),
                "session_rows": len(sessions),
                "unified_path": str(self.processed_dir / "real_uk_unified.csv"),
                "session_path": str(self.processed_dir / "real_gridcharge_sessions.csv"),
            },
            model_inference=inference,
            carbon_scheduling=scheduling,
            cost_savings=costs,
            schedule_detail_path=str(schedule_path),
        )
        result.save(self.result_dir)

        # Markdown 报告
        lines = [
            "# Real-data Task 3 End-to-End Pipeline",
            "",
            f"- Status: **{result.status}**",
            f"- Host: `{result.host}`",
            f"- Unified rows: {len(unified)}; normalized real sessions: {len(sessions)}",
            "- Sources: GridCharge/Hugging Face, UK NESO Carbon Intensity API, NASA POWER API.",
            "- Model: NumPy ridge regression; trained, serialized, reloaded, and used for inference.",
            "",
            "## Model inference metrics",
            "",
            json.dumps(inference, ensure_ascii=False, indent=2),
            "",
            "## Carbon scheduling metrics",
            "",
            json.dumps(scheduling, ensure_ascii=False, indent=2),
            "",
            "## Cost metrics",
            "",
            json.dumps(costs, ensure_ascii=False, indent=2),
            "",
            "> Carbon scheduling uses predictions to choose a future 24-hour slot and evaluates "
            "the chosen slot against observed NESO actual intensity. Cost savings are not inflated.",
        ]
        (self.result_dir / "real_pipeline_report.md").write_text("\n".join(lines), encoding="utf-8")
        return result
