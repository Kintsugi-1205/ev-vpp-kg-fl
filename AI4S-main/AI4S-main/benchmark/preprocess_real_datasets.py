#!/usr/bin/env python3
"""数据预处理（薄调用层）。

业务逻辑位于 infrastructure.data_sources.dataset_preprocessor.DatasetPreprocessor。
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

from infrastructure.data_sources.dataset_preprocessor import DatasetPreprocessor

DEFAULT_RAW = ROOT / "out" / "real_pipeline" / "raw"
DEFAULT_PROCESSED = ROOT / "out" / "real_pipeline" / "processed"


def main() -> int:
    parser = argparse.ArgumentParser(description="清洗真实数据集并构建统一建模表")
    parser.add_argument("--raw-dir", type=Path, default=DEFAULT_RAW)
    parser.add_argument("--processed-dir", type=Path, default=DEFAULT_PROCESSED)
    parser.add_argument("--region", default="City of Edinburgh")
    parser.add_argument("--threads", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    args = parser.parse_args()

    preprocessor = DatasetPreprocessor(
        raw_dir=args.raw_dir,
        processed_dir=args.processed_dir,
        region=args.region,
        threads=args.threads,
    )
    result = preprocessor.process()
    print(json.dumps(result.manifest, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
