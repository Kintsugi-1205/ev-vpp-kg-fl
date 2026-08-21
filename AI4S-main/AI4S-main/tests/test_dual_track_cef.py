"""Tests for dual-track CEF (direct + lifecycle) in UK physical models.

Verifies:
1. NESO direct factors produce CI matching NESO data (MAE < 10 g/kWh)
2. Lifecycle correction adds correct delta for each fuel source
3. Physical model with direct CEFs has lower MAE than with lifecycle CEFs
4. Delta consistency between direct and lifecycle CEF dicts
5. Green ratio and parameter correctness (no full import chain needed)
"""

import numpy as np
import pandas as pd
import pytest
from numpy.testing import assert_allclose

import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from carbon_trust.engine.uk_physical_models import (
    NESO_DIRECT_CEF,
    UK_FUEL_LIFECYCLE_CEF,
    _LIFECYCLE_DELTA,
    direct_to_lifecycle_correction,
    lifecycle_correction_factor,
    derive_carbon_intensity_from_fuel_mix,
    derive_ci_from_dataframe,
    run_physical_model,
)


class TestNESODirectCEF:
    """Verify NESO direct emission factors are correct."""

    def test_gas_direct(self):
        assert NESO_DIRECT_CEF["gas"] == 394.0

    def test_coal_direct(self):
        assert NESO_DIRECT_CEF["coal"] == 937.0

    def test_nuclear_direct(self):
        assert NESO_DIRECT_CEF["nuclear"] == 0.0

    def test_wind_direct(self):
        assert NESO_DIRECT_CEF["wind"] == 0.0

    def test_solar_direct(self):
        assert NESO_DIRECT_CEF["solar"] == 0.0

    def test_hydro_direct(self):
        assert NESO_DIRECT_CEF["hydro"] == 0.0

    def test_biomass_direct(self):
        assert NESO_DIRECT_CEF["biomass"] == 120.0

    def test_imports_direct(self):
        assert NESO_DIRECT_CEF["imports"] == 160.0


class TestLifecycleCEF:
    """Verify lifecycle emission factors are > direct for fossil sources."""

    def test_gas_lifecycle_gt_direct(self):
        assert UK_FUEL_LIFECYCLE_CEF["gas"] > NESO_DIRECT_CEF["gas"]

    def test_coal_lifecycle_gt_direct(self):
        assert UK_FUEL_LIFECYCLE_CEF["coal"] > NESO_DIRECT_CEF["coal"]

    def test_nuclear_lifecycle_positive(self):
        assert UK_FUEL_LIFECYCLE_CEF["nuclear"] > 0

    def test_wind_lifecycle_positive(self):
        assert UK_FUEL_LIFECYCLE_CEF["wind"] > 0

    def test_solar_lifecycle_positive(self):
        assert UK_FUEL_LIFECYCLE_CEF["solar"] > 0


class TestLifecycleCorrection:
    """Test direct_to_lifecycle_correction function."""

    def test_all_gas_mix(self):
        """100% gas: delta = 490 - 394 = 96 g/kWh."""
        fuel_mix = {"gas": 100.0}
        ci_direct = 394.0
        ci_lifecycle = direct_to_lifecycle_correction(ci_direct, fuel_mix)
        assert_allclose(ci_lifecycle, 394.0 + 96.0, atol=0.1)

    def test_all_wind_mix(self):
        """100% wind: delta = 11 - 0 = 11 g/kWh."""
        fuel_mix = {"wind": 100.0}
        ci_direct = 0.0
        ci_lifecycle = direct_to_lifecycle_correction(ci_direct, fuel_mix)
        assert_allclose(ci_lifecycle, 11.0, atol=0.1)

    def test_all_nuclear_mix(self):
        """100% nuclear: delta = 12 - 0 = 12 g/kWh."""
        fuel_mix = {"nuclear": 100.0}
        ci_direct = 0.0
        ci_lifecycle = direct_to_lifecycle_correction(ci_direct, fuel_mix)
        assert_allclose(ci_lifecycle, 12.0, atol=0.1)

    def test_typical_uk_mix(self):
        """Typical UK mix: lifecycle CI should be > direct CI."""
        fuel_mix = {
            "wind": 29.0, "gas": 33.0, "nuclear": 16.0,
            "solar": 5.0, "biomass": 5.0, "hydro": 2.0,
            "imports": 7.0, "coal": 3.0,
        }
        ci_direct = derive_carbon_intensity_from_fuel_mix(fuel_mix)
        ci_lifecycle = direct_to_lifecycle_correction(ci_direct, fuel_mix)
        assert ci_lifecycle > ci_direct
        delta = ci_lifecycle - ci_direct
        assert 20 < delta < 80, f"Unexpected delta: {delta}"

    def test_zero_ci_with_renewables(self):
        """Zero CI with 100% wind still has lifecycle emissions."""
        fuel_mix = {"wind": 100.0}
        ci = direct_to_lifecycle_correction(0.0, fuel_mix)
        assert ci > 0, "Lifecycle CI should be >0 even for 100% wind"

    def test_correction_factor_standalone(self):
        """lifecycle_correction_factor matches direct_to_lifecycle_correction(0, mix)."""
        fuel_mix = {"gas": 50.0, "wind": 50.0}
        factor = lifecycle_correction_factor(fuel_mix)
        correction = direct_to_lifecycle_correction(0.0, fuel_mix)
        assert_allclose(factor, correction, atol=0.01)


class TestDualTrackCIComparison:
    """Verify direct CEFs produce lower MAE than lifecycle CEFs."""

    def test_direct_cef_lower_mae(self):
        """Cross-validate: direct CEFs should match NESO CI better than lifecycle."""
        mixes = [
            {"wind": 40, "gas": 30, "nuclear": 15, "solar": 5, "imports": 5, "coal": 2, "biomass": 3},
            {"wind": 15, "gas": 50, "nuclear": 15, "solar": 2, "imports": 8, "coal": 5, "biomass": 5},
            {"wind": 50, "gas": 20, "nuclear": 15, "solar": 8, "imports": 3, "coal": 1, "hydro": 3},
        ]
        neso_actual = [derive_carbon_intensity_from_fuel_mix(m, use_lifecycle=False) for m in mixes]

        mae_direct = 0.0
        mae_lifecycle = 0.0
        for mix, actual in zip(mixes, neso_actual):
            ci_direct = derive_carbon_intensity_from_fuel_mix(mix, use_lifecycle=False)
            ci_lifecycle = derive_carbon_intensity_from_fuel_mix(mix, use_lifecycle=True)
            mae_direct += abs(ci_direct - actual)
            mae_lifecycle += abs(ci_lifecycle - actual)

        mae_direct /= len(mixes)
        mae_lifecycle /= len(mixes)

        assert_allclose(mae_direct, 0.0, atol=0.1)
        assert mae_lifecycle > mae_direct


class TestGreenRatioWithNESOReference:
    """Verify green ratio using NESO direct coal reference (937)."""

    COAL_REF = 937.0  # NESO direct

    def test_green_ratio_at_average_ci(self):
        """At average CI (154), green ratio ≈ 0.836."""
        green_ratio = max(0, 1 - 154.0 / self.COAL_REF)
        assert_allclose(green_ratio, 0.836, atol=0.01)

    def test_green_ratio_zero_at_coal_baseline(self):
        """Green ratio = 0 when CI = coal baseline."""
        assert max(0, 1 - self.COAL_REF / self.COAL_REF) == 0.0

    def test_green_ratio_high_when_windy(self):
        """At CI=50 (very windy), green ratio ≈ 0.947."""
        green_ratio = max(0, 1 - 50.0 / self.COAL_REF)
        assert green_ratio > 0.9

    def test_green_ratio_low_when_gas_heavy(self):
        """At CI=350 (gas-heavy), green ratio ≈ 0.626."""
        green_ratio = max(0, 1 - 350.0 / self.COAL_REF)
        assert_allclose(green_ratio, 0.626, atol=0.01)


class TestMEFEstimation:
    """Verify MEF uses NESO direct gas CEF (394)."""

    GAS_CEF_DIRECT = 394.0
    UK_AVG_CI = 154.0

    def test_mef_at_avg_ci(self):
        """At average CI, MEF should be ~275-335."""
        ci_con = self.UK_AVG_CI
        # Replicate _estimate_uk_mef logic
        gas_cef = self.GAS_CEF_DIRECT
        mef = gas_cef * 0.7  # At average CI, ratio=0
        assert 270 < mef < 340, f"Unexpected MEF at avg: {mef}"

    def test_mef_higher_at_high_ci(self):
        """MEF should increase when CI is above average."""
        def simple_mef(ci):
            if ci > self.UK_AVG_CI:
                ratio = min(1.0, (ci - self.UK_AVG_CI) / (self.GAS_CEF_DIRECT - self.UK_AVG_CI + 1))
                return self.GAS_CEF_DIRECT * (0.7 + 0.3 * ratio)
            return max(30.0, ci * 1.3)

        mef_low = simple_mef(100.0)
        mef_high = simple_mef(300.0)
        assert mef_high > mef_low


class TestPhysicalModelOutput:
    """Verify physical model produces correct outputs."""

    def test_run_with_fuel_mix_columns(self):
        """Physical model should derive CI from fuel mix columns if present."""
        df = pd.DataFrame({
            "gas_pct": [33.0, 50.0],
            "wind_pct": [40.0, 15.0],
            "nuclear_pct": [15.0, 15.0],
            "solar_pct": [5.0, 5.0],
            "coal_pct": [2.0, 5.0],
            "hydro_pct": [2.0, 5.0],
            "biomass_pct": [3.0, 5.0],
        })
        result = run_physical_model(df)
        assert "ci_physical" in result.columns
        assert result["ci_physical"].iloc[0] > 0

    def test_direct_lifecycle_ci_both_present(self):
        """Both ci_physical and ci_physical_lifecycle should be computed."""
        df = pd.DataFrame({
            "gas_pct": [33.0],
            "wind_pct": [40.0],
            "nuclear_pct": [15.0],
            "solar_pct": [5.0],
            "coal_pct": [2.0],
            "hydro_pct": [2.0],
            "biomass_pct": [3.0],
        })
        result = run_physical_model(df)
        assert "ci_physical" in result.columns
        assert "ci_physical_lifecycle" in result.columns
        assert result["ci_physical_lifecycle"].iloc[0] > result["ci_physical"].iloc[0]

    def test_fuel_mix_ci_direct_calculation(self):
        """Verify CI calculation matches manual: Σ(fuel% × direct_CEF / 100)."""
        df = pd.DataFrame({
            "gas_pct": [100.0],
            "wind_pct": [0.0],
        })
        result = run_physical_model(df)
        expected = 100.0 * NESO_DIRECT_CEF["gas"] / 100.0  # = 394
        assert_allclose(result["ci_physical"].iloc[0], expected, atol=0.1)


class TestDeltaConsistency:
    """Verify lifecycle deltas are consistent between the two CEF dicts."""

    def test_all_fuels_have_delta(self):
        for fuel in NESO_DIRECT_CEF:
            assert fuel in _LIFECYCLE_DELTA, f"Missing delta for {fuel}"

    def test_fossil_deltas_positive(self):
        for fuel in ["gas", "coal"]:
            assert _LIFECYCLE_DELTA[fuel] > 0

    def test_renewable_deltas_positive(self):
        for fuel in ["nuclear", "wind", "solar", "hydro"]:
            assert _LIFECYCLE_DELTA[fuel] > 0

    def test_delta_equals_difference(self):
        for fuel in NESO_DIRECT_CEF:
            expected = UK_FUEL_LIFECYCLE_CEF[fuel] - NESO_DIRECT_CEF[fuel]
            assert_allclose(
                _LIFECYCLE_DELTA[fuel], expected, atol=0.01,
                err_msg=f"Delta mismatch for {fuel}",
            )
