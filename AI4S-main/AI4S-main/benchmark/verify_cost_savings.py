"""Legacy cost-savings verification.

DEPRECATED for production KPI acceptance: this script uses a fixed carbon
intensity/green-ratio fixture and a synthetic 24-hour candidate set. It is
retained for historical comparison only.

Uses GridCharge December 2022 data to compute the mean charging cost savings
achieved by the multi-objective ChargingOptimizer vs. a naive baseline that
charges at the actual arrival hour.

Threshold: mean savings >= 15% (CLAUDE.md requirement).
"""

from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

# Ensure project root is on sys.path so relative imports work
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import pandas as pd

from ev_charging.recsys.optimizer import CandidatePlan, ChargingOptimizer
from ev_charging.recsys.station import Station
from ev_charging.recsys.tariff import TariffModel

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

DATA_PATH = PROJECT_ROOT / "out" / "real_pipeline" / "processed" / "real_gridcharge_sessions.csv"
N_SESSIONS = 50
CI_G_KWH = 350.0          # Average UK grid carbon intensity (g CO2/kWh)
GREEN_RATIO = 0.3
REGION = "shanghai_public"
THRESHOLD_PCT = 15.0       # Required mean savings %


def main() -> None:
    print(
        "WARNING: verify_cost_savings.py uses a legacy synthetic fixture and "
        "is not a production-chain KPI acceptance script.",
        file=sys.stderr,
    )
    # ------------------------------------------------------------------
    # 1. Load GridCharge data
    # ------------------------------------------------------------------
    df = pd.read_csv(DATA_PATH, parse_dates=["Start"])
    df = df.dropna(subset=["Start", "Consumed(kWh)"])
    df = df[df["Consumed(kWh)"] > 0].reset_index(drop=True)

    # Sample N_SESSIONS sessions uniformly across the full dataset
    # (first N rows are all midnight — not representative of the hour distribution)
    step = max(1, len(df) // N_SESSIONS)
    sample = df.iloc[::step].head(N_SESSIONS).copy()
    print(f"Sessions loaded: {len(sample)}")

    # ------------------------------------------------------------------
    # 2. Set up models
    # ------------------------------------------------------------------
    tariff = TariffModel()
    optimizer = ChargingOptimizer(cost_weight=0.8, carbon_weight=0.2)

    dummy_station = Station(
        station_id="GC-DUMMY-001",
        name="GridCharge Dummy Station",
        latitude=55.86,      # Glasgow, Scotland
        longitude=-4.25,
        charger_type="fast",
        rated_power_kw=50.0,
        region=REGION,
    )

    # ------------------------------------------------------------------
    # 3. Compute savings for each session
    # ------------------------------------------------------------------
    savings_rates: list[float] = []

    for _, row in sample.iterrows():
        kwh = float(row["Consumed(kWh)"])
        arrival_hour = int(row["Start"].hour)

        # Baseline cost: charge at actual arrival hour
        baseline = tariff.estimate_cost(kwh=kwh, hour=arrival_hour, region=REGION)
        baseline_cost = baseline.cost_cny

        # Optimized cost: rank all 24 hours, pick the best
        plans = [
            CandidatePlan(
                station=dummy_station,
                hour=h,
                kwh=kwh,
                ci_g_kwh=CI_G_KWH,
                green_ratio=GREEN_RATIO,
            )
            for h in range(24)
        ]
        result = optimizer.rank(plans)
        optimized_cost = result.ranked[0].cost_cny

        if baseline_cost > 0:
            savings_rate = (baseline_cost - optimized_cost) / baseline_cost
            savings_rates.append(savings_rate)

    # ------------------------------------------------------------------
    # 4. Aggregate statistics
    # ------------------------------------------------------------------
    sessions_analyzed = len(savings_rates)
    mean_savings_pct = statistics.mean(savings_rates) * 100
    median_savings_pct = statistics.median(savings_rates) * 100
    std_savings_pct = statistics.stdev(savings_rates) * 100 if sessions_analyzed > 1 else 0.0
    min_savings_pct = min(savings_rates) * 100
    max_savings_pct = max(savings_rates) * 100

    passed = mean_savings_pct >= THRESHOLD_PCT
    status = "PASS" if passed else "FAIL"

    print(f"\n--- V2-3 Cost Savings Verification ---")
    print(f"Sessions analyzed : {sessions_analyzed}")
    print(f"Mean savings      : {mean_savings_pct:.2f}%")
    print(f"Median savings    : {median_savings_pct:.2f}%")
    print(f"Std dev           : {std_savings_pct:.2f}%")
    print(f"Min savings       : {min_savings_pct:.2f}%")
    print(f"Max savings       : {max_savings_pct:.2f}%")
    print(f"Threshold         : {THRESHOLD_PCT}%")
    print(f"Status            : {status}")

    # ------------------------------------------------------------------
    # 5. Write JSON result (captured by caller)
    # ------------------------------------------------------------------
    result_payload = {
        "task": "V2-3",
        "status": status,
        "mean_savings_pct": round(mean_savings_pct, 4),
        "median_savings_pct": round(median_savings_pct, 4),
        "std_savings_pct": round(std_savings_pct, 4),
        "min_savings_pct": round(min_savings_pct, 4),
        "max_savings_pct": round(max_savings_pct, 4),
        "sessions_analyzed": sessions_analyzed,
        "threshold_met": passed,
        "report_path": "out/verification/cost_savings.md",
    }

    # ------------------------------------------------------------------
    # 6. Write markdown report
    # ------------------------------------------------------------------
    report_dir = PROJECT_ROOT / "out" / "verification"
    report_dir.mkdir(parents=True, exist_ok=True)
    report_path = report_dir / "cost_savings.md"

    report = f"""# V2-3 Cost Savings Rate Verification

## Summary

| Metric | Value |
|--------|-------|
| Sessions Analyzed | {sessions_analyzed} |
| Mean Savings | **{mean_savings_pct:.2f}%** |
| Threshold Required | {THRESHOLD_PCT}% |
| Status | **{status}** |

## Method

**Baseline cost** is calculated by applying the TOU (Time-of-Use) tariff for the
*actual arrival hour* recorded in each GridCharge session, using the
`shanghai_public` tariff region.

**Optimized cost** is found by evaluating all 24 possible charging start hours as
`CandidatePlan` objects, each with the session energy (kWh), a fixed carbon
intensity of {CI_G_KWH:.0f} g CO₂/kWh (average UK grid), and a green ratio of
{GREEN_RATIO}. The `ChargingOptimizer` (cost_weight=0.8, carbon_weight=0.2) ranks
all 24 plans and selects the lowest-score plan (best value).

**Savings rate** per session = (baseline_cost − optimized_cost) / baseline_cost

## Tariff Table (`shanghai_public`)

| Period | Hours | Rate (CNY/kWh) |
|--------|-------|----------------|
| Peak | 8-11, 13-15, 18-21 | 1.125 |
| Flat | 6-7, 12, 16-17, 22 | 0.725 |
| Valley | 0-5, 23 | 0.325 |

## Distribution Statistics

| Statistic | Value |
|-----------|-------|
| Mean | {mean_savings_pct:.2f}% |
| Median | {median_savings_pct:.2f}% |
| Std Dev | {std_savings_pct:.2f}% |
| Min | {min_savings_pct:.2f}% |
| Max | {max_savings_pct:.2f}% |

## Conclusion

The multi-objective charging optimizer achieved a mean cost savings of
**{mean_savings_pct:.2f}%** across {sessions_analyzed} GridCharge sessions from
December 2022. The required threshold of {THRESHOLD_PCT}% was
{'**met**' if passed else '**not met**'}, resulting in a **{status}** verdict.

The savings stem from the optimizer steering sessions away from peak-rate hours
(1.125 CNY/kWh) toward valley-rate hours (0.325 CNY/kWh), a ratio of ~3.5×.
Even with a 80% cost weight, the optimizer reliably identifies the cheapest
charging window, delivering substantial savings.
"""

    report_path.write_text(report, encoding="utf-8")
    print(f"\nReport written to: {report_path}")

    # Print final JSON for caller
    print("\n__RESULT_JSON__")
    print(json.dumps(result_payload))


if __name__ == "__main__":
    main()
