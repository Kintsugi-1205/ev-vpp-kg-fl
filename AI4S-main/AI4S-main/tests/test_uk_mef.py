from __future__ import annotations

from carbon_trust.engine.uk_mef import estimate_uk_mef


def test_estimate_uk_mef_low_ci_has_floor_behavior():
    assert estimate_uk_mef(10.0) >= 30.0
    assert estimate_uk_mef(100.0) == 130.0


def test_estimate_uk_mef_high_ci_trends_toward_gas_cef():
    mid = estimate_uk_mef(200.0)
    high = estimate_uk_mef(400.0)
    assert high > mid > 0
    assert high <= 460.0
