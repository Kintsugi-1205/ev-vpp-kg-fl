"""carbon_trust.trust.traceability_service 单元测试。"""
from __future__ import annotations

import pandas as pd
import pytest

from carbon_trust.trust.traceability_service import (
    TraceabilityError,
    TraceabilityService,
)


def _make_sessions(n: int = 3) -> pd.DataFrame:
    return pd.DataFrame({
        "Start": pd.date_range("2024-08-01", periods=n, freq="2h", tz="UTC"),
        "Duration": ["01:00:00"] * n,
        "Consumed(kWh)": [20.0, 30.0, 25.0],
        "CP ID": [f"CP{i}" for i in range(n)],
        "Connector": ["CCS"] * n,
        "Region": ["TestRegion"] * n,
        "source_file": [f"trace{i}.csv" for i in range(n)],
    })


def _make_ci() -> pd.DataFrame:
    idx = pd.date_range("2024-08-01", periods=24, freq="30min", tz="UTC")
    return pd.DataFrame({"timestamp": idx, "intensity_actual": [150.0 + i for i in range(24)]})


def test_coverage_full(tmp_path) -> None:
    service = TraceabilityService(_make_sessions(), _make_ci(), tmp_path)
    result = service.process()
    assert result.total_sessions == 3
    assert result.complete_sessions == 3
    assert result.coverage_pct == 100.0
    assert result.status == "PASS"
    assert result.ledger_valid
    assert result.hash_chain_length >= 3
    assert result.field_stats["F12_ledger_anchor"] == 3


def test_records_have_12_fields(tmp_path) -> None:
    service = TraceabilityService(_make_sessions(), _make_ci(), tmp_path)
    result = service.process()
    record = result.records[0]
    for key in ["timestamp", "power_kw", "energy_kwh", "cp_id", "ci", "green_ratio",
                "lca_params", "reduction", "credit", "manifest", "receipt", "ledger_anchor"]:
        assert key in record


def test_empty_sessions_raises(tmp_path) -> None:
    with pytest.raises(TraceabilityError):
        TraceabilityService(pd.DataFrame(), _make_ci(), tmp_path)


def test_missing_ci_column_raises(tmp_path) -> None:
    with pytest.raises(TraceabilityError):
        TraceabilityService(_make_sessions(), pd.DataFrame({"timestamp": []}), tmp_path)


def test_credit_grade_rules(tmp_path) -> None:
    service = TraceabilityService(_make_sessions(), _make_ci(), tmp_path)
    assert service._credit(0.8, True)["credit_grade"] == "A"
    assert service._credit(0.8, False)["credit_grade"] == "A"
    assert service._credit(0.2, True)["credit_grade"] == "B"
    assert service._credit(0.05, True)["credit_grade"] == "C"
    assert service._credit(0.8, True)["type"] == "A_green"
    assert service._credit(0.8, False)["type"] == "B_shift"
