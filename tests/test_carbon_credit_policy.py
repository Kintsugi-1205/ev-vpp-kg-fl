from __future__ import annotations

import pytest

from ev_vpp.carbon.accounting import CarbonAccountingService, CarbonRecord
from ev_vpp.carbon.credits import calculate_carbon_credit, calculate_period_score
from ev_vpp.governance.settlement import ValueSettlement


def test_v2_credit_exact_values_and_quality_discount():
    trusted = calculate_carbon_credit(
        energy_kwh=18.5,
        location_ci_g_per_kwh=315,
        metering_source="verified",
        factor_source="official_time_region",
    )
    manual = calculate_carbon_credit(
        energy_kwh=18.5,
        location_ci_g_per_kwh=315,
    )

    assert trusted.baseline_emission_kg == 9.8161
    assert trusted.location_emission_kg == 5.8275
    assert trusted.avoided_emission_kg == 3.9886
    assert trusted.carbon_points == 47.989488
    assert manual.data_quality_factor == 0.6
    assert manual.carbon_points == 28.793693


def test_region_dispatch_baseline_zero_energy_and_no_negative_points():
    regional = calculate_carbon_credit(
        energy_kwh=10,
        location_ci_g_per_kwh=400,
        region="north",
    )
    dispatched = calculate_carbon_credit(
        energy_kwh=10,
        location_ci_g_per_kwh=400,
        dispatch_reference="dispatch-1",
        counterfactual_ci_g_per_kwh=700,
    )
    above_baseline = calculate_carbon_credit(
        energy_kwh=10,
        location_ci_g_per_kwh=700,
    )
    empty = calculate_carbon_credit(
        energy_kwh=0,
        location_ci_g_per_kwh=300,
    )

    assert regional.baseline_ci_g_per_kwh == 636.1
    assert dispatched.baseline_source == "dispatch:dispatch-1"
    assert dispatched.baseline_ci_g_per_kwh == 700
    assert above_baseline.carbon_points == 0
    assert empty.location_emission_kg == 0
    assert empty.carbon_points == 0

    with pytest.raises(ValueError):
        calculate_carbon_credit(energy_kwh=1, location_ci_g_per_kwh=1, certified_green_ratio=1.1)


def test_verified_green_claim_changes_market_emission_not_location_points():
    unverified = calculate_carbon_credit(
        energy_kwh=18.5,
        location_ci_g_per_kwh=315,
        metering_source="verified",
        factor_source="official_time_region",
        certified_green_ratio=0.72,
        green_certificate_id="GEC-001",
    )
    verified = calculate_carbon_credit(
        energy_kwh=18.5,
        location_ci_g_per_kwh=315,
        metering_source="verified",
        factor_source="official_time_region",
        certified_green_ratio=0.72,
        green_certificate_id="GEC-001",
        green_certificate_retired=True,
        green_certificate_time_matched=True,
    )

    assert unverified.market_emission_kg == 9.8161
    assert unverified.claimed_green_ratio == 0.72
    assert unverified.certified_green_ratio == 0
    assert unverified.green_certificate_id == "GEC-001"
    assert verified.market_emission_kg == 2.748508
    assert verified.verified_green_kwh == 13.32
    assert verified.carbon_points == unverified.carbon_points

    score = calculate_period_score([verified], total_energy_kwh=18.5)
    assert score.verified_green_ratio == 0.72
    assert score.carbon_priority_score == 0.314665


def test_accounting_deduplicates_period_and_builds_priority_score():
    service = CarbonAccountingService()
    record = CarbonRecord(
        vpp_id="VPP-A",
        hour=12,
        period_id="period-1",
        energy_kwh=20,
        carbon_intensity_g_per_kwh=300,
        metering_source="verified",
        factor_source="official_time_region",
    )
    summary = service.summarize([record, record])["VPP-A"]

    assert summary.total_energy_kwh == 20
    assert summary.total_carbon_points > 0
    assert 0 < summary.carbon_priority_score < 1
    assert summary.credit_policy_version == "ev-vpp-carbon-v2"


def test_carbon_score_affects_priority_but_not_revenue_share_or_hard_gate():
    settlement = ValueSettlement(priority_threshold=0.55)
    result = settlement.settle(
        "VPP-A",
        contribution_score=0.5,
        total_score=1.0,
        carbon_priority_score=0.9,
        base_eligible=True,
    )
    blocked = settlement.settle(
        "VPP-B",
        contribution_score=0.8,
        total_score=1.0,
        carbon_priority_score=1.0,
        base_eligible=False,
    )

    assert result.combined_priority_score == 0.62
    assert result.priority_credit == 620
    assert result.priority_token is True
    assert result.revenue_share == 0.5
    assert blocked.combined_priority_score == 0.86
    assert blocked.priority_token is False
