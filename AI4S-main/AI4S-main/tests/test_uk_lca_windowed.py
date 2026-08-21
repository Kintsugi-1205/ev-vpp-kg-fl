from __future__ import annotations

import pandas as pd

from carbon_trust.engine.uk_lca_windowed import UKLCAEngine


def test_windowed_lca_rolls_up_episode_results():
    engine = UKLCAEngine(model_path="/tmp/does-not-exist.json", unified_dataset_path="/tmp/does-not-exist.csv")
    aligned = pd.DataFrame([
        {
            "episode_id": 1,
            "period_start": pd.Timestamp("2024-01-01T08:00:00Z"),
            "period_end": pd.Timestamp("2024-01-01T08:30:00Z"),
            "energy_kwh": 5.0,
            "duration_hours": 0.5,
            "avg_power_kw": 10.0,
            "allocation_strategy": "uniform",
            "session_start": pd.Timestamp("2024-01-01T08:00:00Z"),
            "session_duration_hours": 1.0,
            "session_energy_kwh": 10.0,
            "cp_id": 1,
            "connector": 2,
            "ci_gen": 120.0,
            "ci_con": 105.6,
            "ci_mef": 156.0,
            "temperature": 12.0,
            "ci_source": "hybrid_lifecycle",
            "green_ratio": 0.5,
        },
        {
            "episode_id": 1,
            "period_start": pd.Timestamp("2024-01-01T08:30:00Z"),
            "period_end": pd.Timestamp("2024-01-01T09:00:00Z"),
            "energy_kwh": 5.0,
            "duration_hours": 0.5,
            "avg_power_kw": 10.0,
            "allocation_strategy": "uniform",
            "session_start": pd.Timestamp("2024-01-01T08:00:00Z"),
            "session_duration_hours": 1.0,
            "session_energy_kwh": 10.0,
            "cp_id": 1,
            "connector": 2,
            "ci_gen": 140.0,
            "ci_con": 123.2,
            "ci_mef": 182.0,
            "temperature": 12.0,
            "ci_source": "hybrid_lifecycle",
            "green_ratio": 0.45,
        },
    ])

    out = engine.calculate_episode_lca_windowed(aligned, scenario="Office")
    assert len(out) == 1
    row = out.iloc[0]
    assert row["episode_id"] == 1
    assert row["total_energy_kwh"] == 10.0
    assert row["carbon_gen_kg"] > 0
    assert row["total_grid_demand_kwh"] >= row["total_energy_kwh"]
