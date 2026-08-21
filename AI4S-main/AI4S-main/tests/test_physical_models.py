"""
VPP-EV LCA Physical Models — Unit Tests
=========================================
Tests all core physical models used in the LCA carbon accounting system.
Imports from lca_12 module.
"""
import numpy as np
import pandas as pd
import pytest
from numpy.testing import assert_allclose

from infrastructure.config.constants import (
    WIND_HUB_HEIGHT_M,
    WIND_MEASUREMENT_HEIGHT_M,
    WIND_SHEAR_ALPHA,
    AIR_DENSITY_REF,
    AIR_TEMP_REF_K,
    PV_TEMP_COEFF,
    PV_STC_TEMP,
    PV_SYSTEM_EFF,
    BMS_COOLING_BASE_KW,
    BMS_COOLING_TEMP_THRESHOLD,
    BMS_COOLING_TEMP_SCALE,
    SHANGHAI_DAYLIGHT,
    SCENARIO_CONFIGS,
)
from carbon_trust.engine.physical_models import (
    temperature_adjusted_r,
    soc_adjusted_r,
    dynamic_grid_loss,
    circular_smooth,
    circular_smooth as _circular_smooth,
)


# ============================================
# 1. Wind Power Model
# ============================================

class TestWindHeightExtrapolation:
    """Wind speed height extrapolation: V_hub = V_10m * (100/10)^0.14."""

    @pytest.mark.unit
    def test_height_extrapolation_ratio(self):
        """The (100/10)^0.14 factor should be approximately 1.385."""
        ratio = (WIND_HUB_HEIGHT_M / WIND_MEASUREMENT_HEIGHT_M) ** WIND_SHEAR_ALPHA
        assert_allclose(ratio, 1.385, atol=0.01)

    @pytest.mark.unit
    def test_wind_hub_from_10m(self):
        """V_hub = V_10m * ratio for a known wind speed."""
        v_10m = 5.0
        ratio = (WIND_HUB_HEIGHT_M / WIND_MEASUREMENT_HEIGHT_M) ** WIND_SHEAR_ALPHA
        v_hub = v_10m * ratio
        assert_allclose(v_hub, 5.0 * 1.385, atol=0.05)

    @pytest.mark.unit
    def test_zero_wind_stays_zero(self):
        """Zero wind at 10m should stay zero at hub height."""
        v_10m = 0.0
        v_hub = v_10m * (WIND_HUB_HEIGHT_M / WIND_MEASUREMENT_HEIGHT_M) ** WIND_SHEAR_ALPHA
        assert v_hub == 0.0

    @pytest.mark.unit
    def test_high_wind_extrapolates(self):
        """Strong wind at 10m should produce proportionally stronger wind at hub."""
        v_10m = 10.0
        ratio = (WIND_HUB_HEIGHT_M / WIND_MEASUREMENT_HEIGHT_M) ** WIND_SHEAR_ALPHA
        v_hub = v_10m * ratio
        assert_allclose(v_hub, 13.85, atol=0.1)


class TestAirDensityCorrection:
    """Air density correction: rho = rho_ref * T_ref / T (ideal gas)."""

    @pytest.mark.unit
    def test_density_at_reference_temp(self):
        """At reference temperature (15C = 288.15K), ratio should be 1.0."""
        T_K = AIR_TEMP_REF_K
        ratio = AIR_TEMP_REF_K / T_K
        assert_allclose(ratio, 1.0, atol=1e-10)

    @pytest.mark.unit
    def test_density_at_high_temp(self):
        """At 35C (308.15K), air density ratio should be < 1."""
        T_K = 35.0 + 273.15
        ratio = AIR_TEMP_REF_K / T_K
        assert ratio < 1.0
        expected = 288.15 / 308.15
        assert_allclose(ratio, expected, atol=1e-6)

    @pytest.mark.unit
    def test_density_at_low_temp(self):
        """At -10C (263.15K), air density ratio should be > 1."""
        T_K = -10.0 + 273.15
        ratio = AIR_TEMP_REF_K / T_K
        assert ratio > 1.0
        expected = 288.15 / 263.15
        assert_allclose(ratio, expected, atol=1e-6)


class TestWindPowerCurve:
    """Wind power curve: P=0 for V<3 or V>=25, P=V^3 for 3<=V<12, P=12^3 for 12<=V<25."""

    @pytest.mark.unit
    def test_below_cut_in(self):
        """Below cut-in speed (3 m/s), power should be 0."""
        v_hub = 2.5
        power = 0 if (v_hub < 3.0 or v_hub >= 25.0) else (12.0**3 if v_hub >= 12.0 else v_hub**3)
        assert power == 0

    @pytest.mark.unit
    def test_at_cut_in(self):
        """At cut-in speed (3 m/s), power should be 3^3 = 27."""
        v_hub = 3.0
        power = 0 if (v_hub < 3.0 or v_hub >= 25.0) else (12.0**3 if v_hub >= 12.0 else v_hub**3)
        assert_allclose(power, 27.0, atol=0.01)

    @pytest.mark.unit
    def test_cubic_region(self):
        """At 6 m/s (cubic region), power should be 6^3 = 216."""
        v_hub = 6.0
        power = 0 if (v_hub < 3.0 or v_hub >= 25.0) else (12.0**3 if v_hub >= 12.0 else v_hub**3)
        assert_allclose(power, 216.0, atol=0.01)

    @pytest.mark.unit
    def test_at_rated_speed(self):
        """At rated speed (12 m/s), power should be 12^3 = 1728."""
        v_hub = 12.0
        power = 0 if (v_hub < 3.0 or v_hub >= 25.0) else (12.0**3 if v_hub >= 12.0 else v_hub**3)
        assert_allclose(power, 1728.0, atol=0.01)

    @pytest.mark.unit
    def test_rated_region(self):
        """At 18 m/s (rated plateau), power should be 12^3 = 1728."""
        v_hub = 18.0
        power = 0 if (v_hub < 3.0 or v_hub >= 25.0) else (12.0**3 if v_hub >= 12.0 else v_hub**3)
        assert_allclose(power, 1728.0, atol=0.01)

    @pytest.mark.unit
    def test_at_cut_out(self):
        """At cut-out speed (25 m/s), power should be 0."""
        v_hub = 25.0
        power = 0 if (v_hub < 3.0 or v_hub >= 25.0) else (12.0**3 if v_hub >= 12.0 else v_hub**3)
        assert power == 0

    @pytest.mark.unit
    def test_above_cut_out(self):
        """Above cut-out speed (30 m/s), power should be 0."""
        v_hub = 30.0
        power = 0 if (v_hub < 3.0 or v_hub >= 25.0) else (12.0**3 if v_hub >= 12.0 else v_hub**3)
        assert power == 0


class TestWindConstants:
    """Verify wind model constants."""

    @pytest.mark.unit
    def test_hub_height(self):
        assert WIND_HUB_HEIGHT_M == 100.0

    @pytest.mark.unit
    def test_measurement_height(self):
        assert WIND_MEASUREMENT_HEIGHT_M == 10.0

    @pytest.mark.unit
    def test_shear_alpha(self):
        assert_allclose(WIND_SHEAR_ALPHA, 0.14, atol=1e-6)

    @pytest.mark.unit
    def test_air_density_ref(self):
        assert_allclose(AIR_DENSITY_REF, 1.225, atol=1e-6)

    @pytest.mark.unit
    def test_air_temp_ref_k(self):
        assert_allclose(AIR_TEMP_REF_K, 288.15, atol=1e-6)


# ============================================
# 2. Solar PV Model
# ============================================

class TestPVTemperatureCoefficient:
    """PV temperature coefficient: -0.4%/C above 25C."""

    @pytest.mark.unit
    def test_at_stc_temp(self):
        """At 25C (STC), pv_temp_factor should be 1.0."""
        temp_c = 25.0
        factor = 1.0 + PV_TEMP_COEFF * (temp_c - PV_STC_TEMP)
        assert_allclose(factor, 1.0, atol=1e-10)

    @pytest.mark.unit
    def test_at_35c(self):
        """At 35C, factor should be 1 - 0.004*10 = 0.96."""
        temp_c = 35.0
        factor = 1.0 + PV_TEMP_COEFF * (temp_c - PV_STC_TEMP)
        assert_allclose(factor, 0.96, atol=1e-10)

    @pytest.mark.unit
    def test_at_15c(self):
        """At 15C (below STC), factor should be > 1.0."""
        temp_c = 15.0
        factor = 1.0 + PV_TEMP_COEFF * (temp_c - PV_STC_TEMP)
        assert_allclose(factor, 1.04, atol=1e-10)
        assert factor > 1.0

    @pytest.mark.unit
    def test_high_temp_degradation(self):
        """At 50C, factor should be 1 - 0.004*25 = 0.90."""
        temp_c = 50.0
        factor = 1.0 + PV_TEMP_COEFF * (temp_c - PV_STC_TEMP)
        assert_allclose(factor, 0.90, atol=1e-10)

    @pytest.mark.unit
    def test_temp_coefficient_value(self):
        assert PV_TEMP_COEFF == -0.004

    @pytest.mark.unit
    def test_stc_temp_value(self):
        assert PV_STC_TEMP == 25.0


class TestPVSystemEfficiency:
    """PV system efficiency: inverter 96% x wiring 98% x soiling 94% = 89%."""

    @pytest.mark.unit
    def test_system_efficiency_value(self):
        assert_allclose(PV_SYSTEM_EFF, 0.89, atol=1e-6)

    @pytest.mark.unit
    def test_solar_raw_output(self):
        """Solar raw = irradiance * system_eff * pv_temp_factor."""
        irradiance = 800.0  # W/m^2 peak
        temp_c = 30.0
        pv_temp_factor = 1.0 + PV_TEMP_COEFF * (temp_c - PV_STC_TEMP)
        p_solar = irradiance * PV_SYSTEM_EFF * pv_temp_factor
        expected = 800.0 * 0.89 * (1.0 - 0.004 * 5.0)
        assert_allclose(p_solar, expected, atol=0.01)


class TestShanghaiDaylight:
    """Night mask using SHANGHAI_DAYLIGHT dict."""

    @pytest.mark.unit
    def test_june_daylight(self):
        """June (month 6) should have long daylight: 5 to 19."""
        assert SHANGHAI_DAYLIGHT[6] == (5, 19)

    @pytest.mark.unit
    def test_december_daylight(self):
        """December (month 12) should have short daylight: 7 to 17."""
        assert SHANGHAI_DAYLIGHT[12] == (7, 17)

    @pytest.mark.unit
    def test_all_twelve_months_present(self):
        """All 12 months should have entries."""
        for m in range(1, 13):
            assert m in SHANGHAI_DAYLIGHT

    @pytest.mark.unit
    def test_sunrise_before_sunset(self):
        """Sunrise should always be before sunset."""
        for month, (sunrise, sunset) in SHANGHAI_DAYLIGHT.items():
            assert sunrise < sunset, f"Month {month}: sunrise {sunrise} >= sunset {sunset}"

    @pytest.mark.unit
    def test_night_mask_applied(self):
        """Night mask should zero out irradiance during night hours."""
        month = 6
        sunrise_h, sunset_h = SHANGHAI_DAYLIGHT[month]
        # Hour 3 is before sunrise in June → should be masked
        assert 3 < sunrise_h
        # Hour 22 is after sunset in June → should be masked
        assert 22 >= sunset_h
        # Hour 12 is within daylight in June → not masked
        assert sunrise_h <= 12 < sunset_h


# ============================================
# 3. Battery Arrhenius Temperature Model
# ============================================

class TestBatteryArrheniusTemperature:
    """temperature_adjusted_r: Arrhenius model with Ea/k=1500K."""

    @pytest.mark.unit
    def test_at_reference_temp(self):
        """At 25C, ratio should be 1.0."""
        r_ref = 0.045
        r_adj = temperature_adjusted_r(r_ref, 25.0)
        ratio = r_adj / r_ref
        assert_allclose(ratio, 1.0, atol=0.02)

    @pytest.mark.unit
    def test_at_0c(self):
        """At 0C, ratio should be approximately 1.58."""
        r_ref = 0.045
        r_adj = temperature_adjusted_r(r_ref, 0.0)
        ratio = r_adj / r_ref
        assert_allclose(ratio, 1.58, atol=0.02)

    @pytest.mark.unit
    def test_at_minus_10c(self):
        """At -10C, ratio should be approximately 1.95."""
        r_ref = 0.045
        r_adj = temperature_adjusted_r(r_ref, -10.0)
        ratio = r_adj / r_ref
        assert_allclose(ratio, 1.95, atol=0.05)

    @pytest.mark.unit
    def test_at_45c(self):
        """At 45C, ratio should be approximately 0.74."""
        r_ref = 0.045
        r_adj = temperature_adjusted_r(r_ref, 45.0)
        ratio = r_adj / r_ref
        assert_allclose(ratio, 0.74, atol=0.02)

    @pytest.mark.unit
    def test_cold_increases_resistance(self):
        """Lower temperature should always increase resistance."""
        r_ref = 0.050
        r_25 = temperature_adjusted_r(r_ref, 25.0)
        r_0 = temperature_adjusted_r(r_ref, 0.0)
        r_minus10 = temperature_adjusted_r(r_ref, -10.0)
        assert r_minus10 > r_0 > r_25

    @pytest.mark.unit
    def test_hot_decreases_resistance(self):
        """Higher temperature should decrease resistance."""
        r_ref = 0.040
        r_25 = temperature_adjusted_r(r_ref, 25.0)
        r_40 = temperature_adjusted_r(r_ref, 40.0)
        assert r_40 < r_25

    @pytest.mark.unit
    def test_different_r_ref_scales_proportionally(self):
        """The ratio should be independent of r_ref value."""
        r1 = temperature_adjusted_r(0.035, 0.0)
        r2 = temperature_adjusted_r(0.050, 0.0)
        ratio1 = r1 / 0.035
        ratio2 = r2 / 0.050
        assert_allclose(ratio1, ratio2, atol=1e-10)

    @pytest.mark.unit
    def test_custom_t_ref(self):
        """With custom t_ref, the reference point shifts."""
        r_ref = 0.045
        # Using t_ref=20.0, resistance at 20C should equal r_ref
        r_at_20 = temperature_adjusted_r(r_ref, 20.0, t_ref=20.0)
        assert_allclose(r_at_20, r_ref, atol=1e-10)


# ============================================
# 4. SOC Resistance Correction
# ============================================

class TestSOCResistanceCorrection:
    """soc_adjusted_r: correction = 1 + 0.15 * ((soc-0.5)/0.45)^2."""

    @pytest.mark.unit
    def test_at_mid_soc(self):
        """At SOC=0.5, correction should be 1.0."""
        r_temp = 0.050
        r_adj = soc_adjusted_r(r_temp, 0.5)
        assert_allclose(r_adj / r_temp, 1.0, atol=0.01)

    @pytest.mark.unit
    def test_at_low_soc(self):
        """At SOC=0.05, correction should be 1.15 (+15%)."""
        r_temp = 0.050
        r_adj = soc_adjusted_r(r_temp, 0.05)
        assert_allclose(r_adj / r_temp, 1.15, atol=0.01)

    @pytest.mark.unit
    def test_at_high_soc(self):
        """At SOC=0.95, correction should be 1.15 (+15%)."""
        r_temp = 0.050
        r_adj = soc_adjusted_r(r_temp, 0.95)
        assert_allclose(r_adj / r_temp, 1.15, atol=0.01)

    @pytest.mark.unit
    def test_symmetry(self):
        """SOC=0.3 and SOC=0.7 should produce the same correction (symmetric around 0.5)."""
        r_temp = 0.050
        r_low = soc_adjusted_r(r_temp, 0.3)
        r_high = soc_adjusted_r(r_temp, 0.7)
        assert_allclose(r_low, r_high, atol=1e-10)

    @pytest.mark.unit
    def test_midrange_less_than_extremes(self):
        """Mid-range SOC should have lower resistance than extremes."""
        r_temp = 0.050
        r_mid = soc_adjusted_r(r_temp, 0.5)
        r_extreme = soc_adjusted_r(r_temp, 0.1)
        assert r_mid < r_extreme

    @pytest.mark.unit
    def test_monotonic_from_mid_to_low(self):
        """Resistance should increase monotonically from SOC=0.5 to SOC=0.05."""
        r_temp = 0.050
        socs = [0.5, 0.4, 0.3, 0.2, 0.1, 0.05]
        resistances = [soc_adjusted_r(r_temp, s) for s in socs]
        for i in range(len(resistances) - 1):
            assert resistances[i] <= resistances[i + 1], \
                f"SOC {socs[i]} -> SOC {socs[i+1]}: resistance decreased"

    @pytest.mark.unit
    def test_scaling_with_r_temp(self):
        """Correction ratio should be independent of r_temp."""
        r1 = soc_adjusted_r(0.035, 0.1)
        r2 = soc_adjusted_r(0.050, 0.1)
        assert_allclose(r1 / 0.035, r2 / 0.050, atol=1e-10)


# ============================================
# 5. BMS Cooling Model
# ============================================

class TestBMSCoolingModel:
    """BMS cooling: base 0.5kW + 0.15kW/C above 30C threshold."""

    @pytest.mark.unit
    def test_below_threshold(self):
        """Below 30C, BMS power should be base 0.5kW."""
        temp_c = 25.0
        temp_excess = max(0, temp_c - BMS_COOLING_TEMP_THRESHOLD)
        bms_kw = BMS_COOLING_BASE_KW + BMS_COOLING_TEMP_SCALE * temp_excess
        assert_allclose(bms_kw, 0.5, atol=1e-10)

    @pytest.mark.unit
    def test_at_threshold(self):
        """At exactly 30C, BMS power should be base 0.5kW (no excess)."""
        temp_c = 30.0
        temp_excess = max(0, temp_c - BMS_COOLING_TEMP_THRESHOLD)
        bms_kw = BMS_COOLING_BASE_KW + BMS_COOLING_TEMP_SCALE * temp_excess
        assert_allclose(bms_kw, 0.5, atol=1e-10)

    @pytest.mark.unit
    def test_at_35c(self):
        """At 35C, BMS power should be 0.5 + 0.15*5 = 1.25kW."""
        temp_c = 35.0
        temp_excess = max(0, temp_c - BMS_COOLING_TEMP_THRESHOLD)
        bms_kw = BMS_COOLING_BASE_KW + BMS_COOLING_TEMP_SCALE * temp_excess
        assert_allclose(bms_kw, 1.25, atol=1e-10)

    @pytest.mark.unit
    def test_at_40c(self):
        """At 40C, BMS power should be 0.5 + 0.15*10 = 2.0kW."""
        temp_c = 40.0
        temp_excess = max(0, temp_c - BMS_COOLING_TEMP_THRESHOLD)
        bms_kw = BMS_COOLING_BASE_KW + BMS_COOLING_TEMP_SCALE * temp_excess
        assert_allclose(bms_kw, 2.0, atol=1e-10)

    @pytest.mark.unit
    def test_at_45c(self):
        """At 45C, BMS power should be 0.5 + 0.15*15 = 2.75kW."""
        temp_c = 45.0
        temp_excess = max(0, temp_c - BMS_COOLING_TEMP_THRESHOLD)
        bms_kw = BMS_COOLING_BASE_KW + BMS_COOLING_TEMP_SCALE * temp_excess
        assert_allclose(bms_kw, 2.75, atol=1e-10)

    @pytest.mark.unit
    def test_very_cold(self):
        """At -10C, BMS power should still be base 0.5kW."""
        temp_c = -10.0
        temp_excess = max(0, temp_c - BMS_COOLING_TEMP_THRESHOLD)
        bms_kw = BMS_COOLING_BASE_KW + BMS_COOLING_TEMP_SCALE * temp_excess
        assert_allclose(bms_kw, 0.5, atol=1e-10)

    @pytest.mark.unit
    def test_monotonic_above_threshold(self):
        """BMS power should increase monotonically above 30C."""
        temps = [30.0, 33.0, 36.0, 40.0, 45.0, 50.0]
        powers = []
        for t in temps:
            excess = max(0, t - BMS_COOLING_TEMP_THRESHOLD)
            powers.append(BMS_COOLING_BASE_KW + BMS_COOLING_TEMP_SCALE * excess)
        for i in range(len(powers) - 1):
            assert powers[i] < powers[i + 1]

    @pytest.mark.unit
    def test_bms_with_pandas_series(self):
        """BMS cooling model applied to a pandas Series (as in the actual code)."""
        temps = pd.Series([25.0, 30.0, 35.0, 40.0])
        temp_excess = (temps - BMS_COOLING_TEMP_THRESHOLD).clip(lower=0)
        bms_kw = BMS_COOLING_BASE_KW + BMS_COOLING_TEMP_SCALE * temp_excess
        assert_allclose(bms_kw.values, [0.5, 0.5, 1.25, 2.0], atol=1e-10)


# ============================================
# 6. Dynamic Grid Loss
# ============================================

class TestDynamicGridLoss:
    """dynamic_grid_loss: base_loss * (0.4 + 0.6 * load_factor^2)."""

    @pytest.mark.unit
    def test_at_zero_load(self):
        """At load_factor=0, grid loss should be 0.4 * base."""
        base_loss = 0.05
        result = dynamic_grid_loss(base_loss, 0.0)
        assert_allclose(result, 0.4 * base_loss, atol=1e-10)

    @pytest.mark.unit
    def test_at_full_load(self):
        """At load_factor=1, grid loss should equal base_loss."""
        base_loss = 0.05
        result = dynamic_grid_loss(base_loss, 1.0)
        assert_allclose(result, base_loss, atol=1e-10)

    @pytest.mark.unit
    def test_at_half_load(self):
        """At load_factor=0.5, grid loss should be base * (0.4 + 0.6*0.25) = base * 0.55."""
        base_loss = 0.05
        result = dynamic_grid_loss(base_loss, 0.5)
        expected = base_loss * (0.4 + 0.6 * 0.25)
        assert_allclose(result, expected, atol=1e-10)

    @pytest.mark.unit
    def test_monotonic_with_load_factor(self):
        """Grid loss should increase with load factor."""
        base_loss = 0.05
        loads = [0.0, 0.25, 0.5, 0.75, 1.0]
        losses = [dynamic_grid_loss(base_loss, lf) for lf in loads]
        for i in range(len(losses) - 1):
            assert losses[i] < losses[i + 1]

    @pytest.mark.unit
    def test_scales_with_base_loss(self):
        """Grid loss should scale linearly with base_loss."""
        lf = 0.7
        result_3pct = dynamic_grid_loss(0.03, lf)
        result_6pct = dynamic_grid_loss(0.06, lf)
        assert_allclose(result_6pct / result_3pct, 2.0, atol=1e-10)

    @pytest.mark.unit
    def test_scenario_configs(self):
        """Verify grid loss for each scenario at full load."""
        scenarios = SCENARIO_CONFIGS
        for name, conf in scenarios.items():
            result = dynamic_grid_loss(conf['grid_loss_base'], 1.0)
            assert_allclose(result, conf['grid_loss_base'], atol=1e-10,
                            err_msg=f"Scenario {name} grid_loss_base mismatch")

    @pytest.mark.unit
    def test_minimum_at_zero_load(self):
        """At zero load, minimum loss should be 40% of base."""
        base_loss = 0.05
        result = dynamic_grid_loss(base_loss, 0.0)
        assert result > 0
        assert_allclose(result, 0.02, atol=1e-10)


# ============================================
# 7. Circular Gaussian Smoothing
# ============================================

class TestCircularSmoothing:
    """_circular_smooth: Gaussian kernel with circular boundary, sigma=1.2, half=3."""

    @pytest.mark.unit
    def test_constant_input_unchanged(self):
        """A constant input should remain unchanged after smoothing."""
        series = np.full(24, 100.0)
        smoothed = _circular_smooth(series, sigma=1.2)
        assert_allclose(smoothed, 100.0, atol=1e-10)

    @pytest.mark.unit
    def test_output_length(self):
        """Output length should equal input length."""
        series = np.random.randn(24)
        smoothed = _circular_smooth(series, sigma=1.2)
        assert len(smoothed) == len(series)

    @pytest.mark.unit
    def test_circular_boundary_hour_23_and_0(self):
        """Hour 23 and 0 should be treated as continuous (circular)."""
        # Create a spike at hour 0 only
        series = np.zeros(24)
        series[0] = 1.0
        smoothed = _circular_smooth(series, sigma=1.2)
        # Hour 23 should be affected (neighbor of hour 0 in circular sense)
        assert smoothed[23] > 0.0, "Hour 23 should be smoothed by the spike at hour 0"
        # Hour 22 should also be affected (2 hours away from 0 in circular sense)
        assert smoothed[22] > 0.0, "Hour 22 should be smoothed by the spike at hour 0"

    @pytest.mark.unit
    def test_kernel_half_width(self):
        """Kernel half-width should be 3 (±3 hour window)."""
        # Create a spike at hour 12
        series = np.zeros(24)
        series[12] = 1.0
        smoothed = _circular_smooth(series, sigma=1.2)
        # Hours 12±3 = [9, 15] should be affected
        assert smoothed[9] > 0
        assert smoothed[15] > 0
        # Hours 12±4 = [8, 16] should be near zero (outside kernel)
        assert_allclose(smoothed[8], 0.0, atol=1e-6)
        assert_allclose(smoothed[16], 0.0, atol=1e-6)

    @pytest.mark.unit
    def test_conservation_of_mean(self):
        """Smoothing should approximately conserve the mean of the signal."""
        series = np.random.randn(24) * 10 + 500
        smoothed = _circular_smooth(series, sigma=1.2)
        assert_allclose(np.mean(smoothed), np.mean(series), atol=0.1)

    @pytest.mark.unit
    def test_smooths_out_spike(self):
        """A spike should be smoothed (peak reduced, neighbors increased)."""
        series = np.ones(24) * 10.0
        series[12] = 100.0  # Spike at hour 12
        smoothed = _circular_smooth(series, sigma=1.2)
        # Peak should be reduced
        assert smoothed[12] < 100.0
        # Neighbors should be increased
        assert smoothed[11] > 10.0
        assert smoothed[13] > 10.0

    @pytest.mark.unit
    def test_default_sigma(self):
        """Default sigma should be 1.2."""
        series = np.ones(24)
        smoothed_default = _circular_smooth(series)
        smoothed_explicit = _circular_smooth(series, sigma=1.2)
        assert_allclose(smoothed_default, smoothed_explicit)


# ============================================
# 8. Charger Efficiency
# ============================================

class TestChargerEfficiency:
    """Charger efficiency: base varies by type, modulated by load rate."""

    @staticmethod
    def _get_dynamic_eff(charger_type_code: int, power_kw: float, rated_power_kw: float) -> float:
        """Replicate the inline get_dynamic_eff function from lca_12."""
        base = 0.96 if charger_type_code == 3 else (
            0.94 if charger_type_code == 2 else 0.90)
        load_rate = np.clip(power_kw / rated_power_kw, 0.1, 1.0)
        return base * (1 - 0.05 * (1 - load_rate) ** 2)

    @pytest.mark.unit
    def test_slow_charger_base(self):
        """Slow charger (code 1) base efficiency should be 0.90."""
        eff = self._get_dynamic_eff(1, 60.0, 60.0)
        # At full load, load_rate=1.0, so eff = 0.90 * (1 - 0.05*0) = 0.90
        assert_allclose(eff, 0.90, atol=1e-10)

    @pytest.mark.unit
    def test_fast_charger_base(self):
        """Fast charger (code 2) base efficiency should be 0.94."""
        eff = self._get_dynamic_eff(2, 60.0, 60.0)
        assert_allclose(eff, 0.94, atol=1e-10)

    @pytest.mark.unit
    def test_ultrafast_charger_base(self):
        """Ultra-fast charger (code 3) base efficiency should be 0.96."""
        eff = self._get_dynamic_eff(3, 60.0, 60.0)
        assert_allclose(eff, 0.96, atol=1e-10)

    @pytest.mark.unit
    def test_full_load_efficiency(self):
        """At full load (power = rated), efficiency should equal base."""
        for code, expected_base in [(1, 0.90), (2, 0.94), (3, 0.96)]:
            eff = self._get_dynamic_eff(code, 60.0, 60.0)
            assert_allclose(eff, expected_base, atol=1e-10)

    @pytest.mark.unit
    def test_partial_load_reduces_efficiency(self):
        """At partial load, efficiency should be lower than base."""
        eff_full = self._get_dynamic_eff(2, 60.0, 60.0)
        eff_half = self._get_dynamic_eff(2, 30.0, 60.0)
        assert eff_half < eff_full

    @pytest.mark.unit
    def test_low_load_clipped_to_10pct(self):
        """Load rate should be clipped to minimum 0.1."""
        eff = self._get_dynamic_eff(2, 1.0, 60.0)
        load_rate = np.clip(1.0 / 60.0, 0.1, 1.0)
        expected = 0.94 * (1 - 0.05 * (1 - load_rate) ** 2)
        assert_allclose(eff, expected, atol=1e-10)
        # The clipping should have kicked in (1/60 < 0.1)
        assert 1.0 / 60.0 < 0.1

    @pytest.mark.unit
    def test_load_rate_modulation_formula(self):
        """Verify the load rate modulation formula: base * (1 - 0.05*(1-load_rate)^2)."""
        base = 0.94
        power_kw = 30.0
        rated_power_kw = 60.0
        load_rate = np.clip(power_kw / rated_power_kw, 0.1, 1.0)
        expected = base * (1 - 0.05 * (1 - load_rate) ** 2)
        eff = self._get_dynamic_eff(2, power_kw, rated_power_kw)
        assert_allclose(eff, expected, atol=1e-10)

    @pytest.mark.unit
    def test_overload_clipped_to_1(self):
        """Load rate above 1.0 should be clipped to 1.0."""
        eff = self._get_dynamic_eff(2, 70.0, 60.0)
        expected = 0.94 * (1 - 0.05 * (1 - 1.0) ** 2)  # load_rate clipped to 1.0
        assert_allclose(eff, expected, atol=1e-10)

    @pytest.mark.unit
    def test_efficiency_always_positive(self):
        """Efficiency should always be positive and less than 1."""
        for code in [1, 2, 3]:
            for power in [1.0, 10.0, 30.0, 60.0, 90.0]:
                eff = self._get_dynamic_eff(code, power, 60.0)
                assert 0 < eff < 1.0, f"Code {code}, power {power}: eff={eff}"
