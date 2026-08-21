#!/usr/bin/env python3
"""数据拉取（薄调用层）。

业务逻辑位于 infrastructure.data_sources.dataset_fetcher.DatasetFetcher。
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

from infrastructure.data_sources.dataset_fetcher import DatasetFetcher

DEFAULT_RAW = ROOT / "out" / "real_pipeline" / "raw"


def main() -> int:
    parser = argparse.ArgumentParser(description="拉取真实公开数据集（GridCharge/NESO/NASA）")
    parser.add_argument("--raw-dir", type=Path, default=DEFAULT_RAW)
    parser.add_argument("--region", default="City of Edinburgh", help="single region")
    parser.add_argument("--regions", nargs="*", default=None, help="multiple regions")
    parser.add_argument("--max-files", type=int, default=3, help="max files per region; 0 = all")
    parser.add_argument("--threads", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    args = parser.parse_args()

    regions = args.regions if args.regions else [args.region]
    fetcher = DatasetFetcher(
        raw_dir=args.raw_dir,
        regions=regions,
        max_files_per_region=args.max_files,
        threads=args.threads,
    )
    result = fetcher.fetch()
    print(json.dumps(result.manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
