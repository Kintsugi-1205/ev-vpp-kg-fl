from __future__ import annotations

import pandas as pd

from carbon_trust.engine.session_allocator import allocate_sessions_to_periods


def test_uniform_allocation_preserves_energy_and_duration():
    sessions = pd.DataFrame([
        {
            "Start": pd.Timestamp("2024-01-01T08:10:00Z"),
            "Duration_hours": 2.0,
            "Consumed(kWh)": 20.0,
            "CP ID": 1,
            "Connector": 2,
        }
    ])

    out = allocate_sessions_to_periods(sessions, strategy="uniform")
    assert not out.empty
    assert abs(out["energy_kwh"].sum() - 20.0) < 1e-9
    assert abs(out["duration_hours"].sum() - 2.0) < 1e-9
    assert out["allocation_strategy"].nunique() == 1
    assert out["allocation_strategy"].iloc[0] == "uniform"


def test_uniform_allocation_spans_multiple_periods():
    sessions = pd.DataFrame([
        {
            "Start": pd.Timestamp("2024-01-01T08:10:00Z"),
            "Duration_hours": 1.2,
            "Consumed(kWh)": 12.0,
            "CP ID": 1,
            "Connector": 2,
        }
    ])

    out = allocate_sessions_to_periods(sessions, strategy="uniform")
    assert len(out) >= 2
