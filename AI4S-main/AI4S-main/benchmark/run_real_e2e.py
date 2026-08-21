#!/usr/bin/env python3
"""真实数据全链路（薄调用层）。

业务逻辑位于 infrastructure.core.real_pipeline_service.RealPipelineService，
数据拉取/预处理/模型/调度评估均位于各生产模块。
本脚本仅负责参数解析、创建服务并打印结果。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from infrastructure.core.real_pipeline_service import PipelineConfig, RealPipelineService


def main() -> int:
    parser = argparse.ArgumentParser(description="真实数据端到端管道（拉取→清洗→模型→推理→指标）")
    parser.add_argument("--max-files", type=int, default=3)
    parser.add_argument("--threads", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    parser.add_argument("--skip-download", action="store_true")
    args = parser.parse_args()

    service = RealPipelineService(
        raw_dir=ROOT / "out" / "real_pipeline" / "raw",
        processed_dir=ROOT / "out" / "real_pipeline" / "processed",
        model_dir=ROOT / "out" / "real_pipeline" / "model",
        result_dir=ROOT / "out" / "real_pipeline" / "results",
    )
    config = PipelineConfig(
        max_files=args.max_files,
        threads=args.threads,
        skip_download=args.skip_download,
    )
    result = service.run(config)
    print(json.dumps(result.__dict__, ensure_ascii=False, indent=2, default=str))
    return 0 if result.status == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
