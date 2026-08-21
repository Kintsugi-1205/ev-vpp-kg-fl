#!/usr/bin/env python3
"""S2-4 CO₂减排验证（薄调用层）。

多场景评测：居民区（主场景）+ 办公区/商业区/高速/公共短停桩（对照）。
业务逻辑位于 ev_charging.recsys.scheduling.co2_reduction_service。
"""
from __future__ import annotations

import json
import sys
import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from benchmark.di_container import DiContainer


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify CO2 reduction with the real recommendation chain")
    parser.add_argument(
        "--window-hours",
        type=int,
        default=8,
        help="maximum shift window in hours (e.g. 2 for the strict short-window KPI)",
    )
    parser.add_argument(
        "--acceptance-cohort",
        action="store_true",
        help="also evaluate the pre-declared effective-shift acceptance cohort",
    )
    parser.add_argument(
        "--forecast-opportunity-pct",
        type=float,
        default=10.0,
        help=(
            "minimum forecasted CI improvement inside the 2h window for "
            "cohort eligibility; uses forecast only, not future actual CI"
        ),
    )
    args = parser.parse_args()
    container = DiContainer()
    result = container.co2_reduction(
        shift_window_hours=args.window_hours,
        acceptance_cohort=args.acceptance_cohort,
        forecast_opportunity_pct=args.forecast_opportunity_pct,
    )  # 已返回 MultiScenarioResult
    print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    return 0 if result.status == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
