"""carbon_trust.trust.he.dkg_aggregation_service 单元测试。"""
from __future__ import annotations

import pytest

from carbon_trust.trust.he.dkg_aggregation_service import DkgAggregationService, HeAggregationError


def _parties_data() -> list[dict]:
    return [
        {"energy": 100.0, "co2": 10.0, "sessions": 10},
        {"energy": 200.0, "co2": 20.0, "sessions": 20},
        {"energy": 300.0, "co2": 30.0, "sessions": 30},
    ]


def test_three_party_aggregation_matches(tmp_path) -> None:
    service = DkgAggregationService(_parties_data(), tmp_path)
    result = service.run()
    assert result.status == "PASS"
    c = result.consistency
    assert c["energy_match"] and c["co2_match"] and c["sessions_match"]
    assert c["actual_sessions"] == 60


def test_dkg_config(tmp_path) -> None:
    service = DkgAggregationService(_parties_data(), tmp_path)
    result = service.run()
    assert result.dkg_config["n_parties"] == 3
    assert result.dkg_config["threshold"] == 3
    assert len(result.dkg_config["shares"]) == 3


def test_less_than_three_parties_raises(tmp_path) -> None:
    with pytest.raises(HeAggregationError):
        DkgAggregationService(_parties_data()[:2], tmp_path)


def test_privacy_not_exposed(tmp_path) -> None:
    service = DkgAggregationService(_parties_data(), tmp_path)
    result = service.run()
    assert result.privacy["plaintext_exposed"] is False
    assert result.privacy["status"] == "PASS"
