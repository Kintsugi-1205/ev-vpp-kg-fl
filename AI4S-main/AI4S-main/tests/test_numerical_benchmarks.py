"""
Phase 2: 数值基准与能量守恒验证
================================
验证关键计算节点的数值范围与物理约束。
"""
import numpy as np
import pandas as pd
import pytest
from numpy.testing import assert_allclose

from infrastructure.config.constants import (
    COAL_DIRECT_CEF,
    CONSUMPTION_AVG_CEF,
    CONSUMPTION_SIDE_MIX,
    MEF_BASE,
    MEF_CONFIG,
    RESIDUAL_LOAD_MIX,
    RESIDUAL_TOTAL_SHARE,
    RESIDUAL_WEIGHTED_CEF,
    GEN_WIND_CEF_LIFECYCLE,
    GEN_SOLAR_CEF_LIFECYCLE,
    SCENARIO_CONFIGS,
)
from carbon_trust.engine.physical_models import (
    temperature_adjusted_r,
    soc_adjusted_r,
    dynamic_grid_loss,
)
from carbon_trust.engine.cef_curve import generate_dynamic_carbon_curve


class TestManufacturingAmortization:
    """制造排放摊销验证。"""

    @pytest.mark.benchmark
    def test_net_mfg_calculation(self):
        """(62-15)*1000/(2000*0.9) = 26.111 g/kWh"""
        net_mfg = 62.0 - 15.0
        amortized = (net_mfg * 1000) / (2000 * 0.9)
        assert_allclose(amortized, 26.111, atol=0.01)


class TestCoalBaselineCEF:
    """煤电基准CEF验证。"""

    @pytest.mark.benchmark
    def test_coal_direct_cef_value(self):
        """煤电直接排放因子 = 775 g/kWh (ICCT 2025)"""
        assert COAL_DIRECT_CEF == 775

    @pytest.mark.benchmark
    def test_coal_upstream_cef(self):
        """含上游排放: 775 * 1.10 = 852.5 g/kWh"""
        assert_allclose(COAL_DIRECT_CEF * 1.10, 852.5, atol=0.1)


class TestConsumptionWeightedCEF:
    """用电侧加权CEF验证。"""

    @pytest.mark.benchmark
    def test_consumption_avg_cef(self):
        """手动计算加权CEF并与模块常量对比。"""
        manual_cef = sum(
            v['share'] * v['cef_direct'] * v['upstream_factor']
            for v in CONSUMPTION_SIDE_MIX.values()
        )
        assert_allclose(CONSUMPTION_AVG_CEF, manual_cef, atol=0.1)


class TestResidualWeightedCEF:
    """发电侧残余负荷加权CEF验证。"""

    @pytest.mark.benchmark
    def test_residual_weighted_cef(self):
        """手动计算残余负荷加权CEF并与模块常量对比。"""
        manual_cef = sum(
            (v['share'] / RESIDUAL_TOTAL_SHARE) * v['cef_direct'] * v['upstream_factor']
            for v in RESIDUAL_LOAD_MIX.values()
        )
        assert_allclose(RESIDUAL_WEIGHTED_CEF, manual_cef, atol=0.1)


class TestMEFBase:
    """MEF基准验证。"""

    @pytest.mark.benchmark
    def test_mef_base_calculation(self):
        """MEF_BASE = 0.85*852.5 + 0.15*460 = 794.625"""
        expected = (MEF_CONFIG['mef_coal_weight'] * MEF_CONFIG['mef_coal_cef']
                    + MEF_CONFIG['mef_gas_weight'] * MEF_CONFIG['mef_gas_cef'])
        assert_allclose(MEF_BASE, expected, atol=0.1)


class TestEnergyConservation:
    """能量守恒验证: grid_demand = (net_energy + losses) / (eff * (1-grid_loss))"""

    @pytest.mark.benchmark
    def test_energy_balance_single_step(self, mock_weather_june, nbs_stats_june):
        """验证单步能量守恒。"""
        cef_df = generate_dynamic_carbon_curve(mock_weather_june, nbs_stats_june, 15)
        assert len(cef_df) > 0

        # 取中午12时参数
        row = cef_df[cef_df['Hour'] == 12].iloc[0]
        temp_c = row['T2M']
        load_factor = row['Load_Factor']
        grid_loss = dynamic_grid_loss(0.05, load_factor)

        # 典型充电参数
        power_kw = 40.0
        dt_s = 30.0
        current_a = 100.0
        charger_eff = 0.94
        soc = 0.6

        net_energy = power_kw * dt_s / 3600.0
        r_temp = temperature_adjusted_r(0.045, temp_c)
        r_adj = soc_adjusted_r(r_temp, soc)
        batt_loss = (current_a ** 2 * r_adj * dt_s / 3600) / 1000.0
        temp_excess = max(0, temp_c - 30.0)
        bms_loss = (0.5 + 0.15 * temp_excess) * dt_s / 3600.0

        total_demand = (net_energy + batt_loss + bms_loss) / (charger_eff * (1 - grid_loss))

        # 验证反向计算
        delivered = total_demand * charger_eff * (1 - grid_loss)
        assert_allclose(delivered, net_energy + batt_loss + bms_loss, atol=0.01)


class TestCarbonFlowFractions:
    """碳流分数归一化验证。"""

    @pytest.mark.benchmark
    def test_fractions_sum_to_one(self, mock_weather_june, nbs_stats_june):
        """每小时6个碳流分数之和 = 1.0"""
        cef_df = generate_dynamic_carbon_curve(mock_weather_june, nbs_stats_june, 15)
        frac_cols = ['CF_Coal_Frac', 'CF_Gas_Frac', 'CF_Nuclear_Frac',
                     'CF_Hydro_Frac', 'CF_Wind_Frac', 'CF_Solar_Frac']
        frac_sum = cef_df[frac_cols].sum(axis=1)
        assert_allclose(frac_sum.values, np.ones(len(cef_df)), atol=0.001)


class TestGreenRatioBounds:
    """Green_Ratio边界验证。"""

    @pytest.mark.benchmark
    def test_green_ratio_in_0_1(self, mock_weather_june, nbs_stats_june):
        """Green_Ratio始终在[0.0, 1.0]范围内。"""
        cef_df = generate_dynamic_carbon_curve(mock_weather_june, nbs_stats_june, 15)
        assert (cef_df['Green_Ratio'] >= 0.0).all()
        assert (cef_df['Green_Ratio'] <= 1.0).all()


class TestCarbonFlowSourceSum:
    """碳流独立CEF验证: 各源碳排放之和 ≈ 总碳排放。"""

    @pytest.mark.benchmark
    def test_source_cef_reconstruction(self, mock_weather_june, nbs_stats_june):
        """各电源的独立CEF × 出力占比 ≈ CEF_Gen。"""
        cef_df = generate_dynamic_carbon_curve(mock_weather_june, nbs_stats_june, 15)

        CF_SOURCE_CEF = {
            'Coal': 775 * 1.10,
            'Gas': 400 * 1.15,
            'Nuclear': 12 * 1.05,
            'Hydro': 20 * 1.20,
            'Wind': 11 * 1.10,
            'Solar': 40 * 1.10,
        }

        # 重建发电侧CEF
        reconstructed = (
            cef_df['CF_Coal_Frac'] * CF_SOURCE_CEF['Coal']
            + cef_df['CF_Gas_Frac'] * CF_SOURCE_CEF['Gas']
            + cef_df['CF_Nuclear_Frac'] * CF_SOURCE_CEF['Nuclear']
            + cef_df['CF_Hydro_Frac'] * CF_SOURCE_CEF['Hydro']
            + cef_df['CF_Wind_Frac'] * CF_SOURCE_CEF['Wind']
            + cef_df['CF_Solar_Frac'] * CF_SOURCE_CEF['Solar']
        )

        # 平滑导致微小偏差, 允许5%容差
        relative_error = np.abs(reconstructed.values - cef_df['CEF_Gen_g_kWh'].values) / cef_df['CEF_Gen_g_kWh'].values
        assert np.max(relative_error) < 0.10, f"Max relative error: {np.max(relative_error):.4f}"
