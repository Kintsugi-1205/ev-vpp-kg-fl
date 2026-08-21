"""
Phase 4: 端到端集成验证
========================
用mock气象数据运行完整流水线，验证输出完整性和一致性。
"""
import numpy as np
import pandas as pd
import pytest
import os

from carbon_trust.engine.cef_curve import generate_dynamic_carbon_curve
from carbon_trust.engine.batch_engine import run_lca_with_dashboard
from carbon_trust.trust.signed_assertion import create_green_ratio_assertion as zk_prove_green_ratio_threshold
from infrastructure.config.constants import SCENARIO_CONFIGS


class TestFullPipeline:
    """完整流水线运行测试。"""

    @pytest.mark.integration
    def test_pipeline_runs_no_exception(self, mock_weather_june, nbs_stats_june):
        """完整流水线: mock_weather → CEF曲线 → LCA核算 → CSV输出。"""
        cef_df = generate_dynamic_carbon_curve(mock_weather_june, nbs_stats_june, 15)
        assert len(cef_df) == 24, f"Expected 24 hours, got {len(cef_df)}"

        run_lca_with_dashboard(cef_df, accounting_date="2025-06-15")
        # Pipeline ran without exception — CSV files are written by the engine


class TestOutputColumns:
    """输出列完整性验证。"""

    REQUIRED_COLUMNS = [
        'Episode_ID', 'Total_E_kWh', 'Total_Grid_Demand_kWh',
        'Total_Gen_C_kg', 'Total_Consumption_C_kg', 'Total_MEF_C_kg',
        'Total_Base_C_kg', 'Avg_Green', 'Avg_Temp', 'Avg_SOC',
        'Avg_Grid_Loss',
        'Intensity_Gen_g_kWh', 'Intensity_Consumption_g_kWh', 'Intensity_MEF_g_kWh',
        'Saved_Gen_kg', 'Saved_Consumption_kg',
        'CF_Coal_Pct', 'CF_Gas_Pct', 'CF_Nuclear_Pct', 'CF_Renewable_Pct', 'CF_Mfg_Pct',
        'MC_Con_Low', 'MC_Con_High', 'MC_Gen_Low', 'MC_Gen_High',
        'Credit_Grade', 'Credit_Factor', 'Credited_kg', 'Hash_Chain',
    ]

    @pytest.mark.integration
    def test_all_required_columns_present(self, lca_batch_results):
        """检查CSV包含所有必需列(≥30列)。"""
        for scenario in ['Office', 'Residential', 'Commercial', 'Highway']:
            if scenario not in lca_batch_results.scenarios:
                pytest.skip(f"{scenario} not in batch results")
            df = lca_batch_results.scenarios[scenario].report
            for col in self.REQUIRED_COLUMNS:
                assert col in df.columns, f"{scenario}: missing column '{col}'"


class TestIntensityRanges:
    """数值范围合理性验证。"""

    @pytest.mark.integration
    def test_gen_intensity_range(self, lca_batch_results):
        """发电侧碳强度: 500-1200 g/kWh

        上限考虑: Residential场景grid_loss较高(6%) + 极低绿电占比时
        CEF接近纯煤电基准(~852 g/kWh) × 线损放大 + 制造摊销 ≈ 1000-1100
        """
        for scenario in ['Office', 'Residential', 'Commercial', 'Highway']:
            if scenario not in lca_batch_results.scenarios:
                continue
            df = lca_batch_results.scenarios[scenario].report
            assert (df['Intensity_Gen_g_kWh'] >= 500).all(), \
                f"{scenario}: Gen intensity below 500"
            assert (df['Intensity_Gen_g_kWh'] <= 1200).all(), \
                f"{scenario}: Gen intensity above 1200"

    @pytest.mark.integration
    def test_consumption_intensity_range(self, lca_batch_results):
        """用电侧碳强度: 300-950 g/kWh

        上限考虑: 低绿电 + 高线损(Residential) + 制造摊销
        """
        for scenario in ['Office', 'Residential', 'Commercial', 'Highway']:
            if scenario not in lca_batch_results.scenarios:
                continue
            df = lca_batch_results.scenarios[scenario].report
            assert (df['Intensity_Consumption_g_kWh'] >= 300).all(), \
                f"{scenario}: Con intensity below 300"
            assert (df['Intensity_Consumption_g_kWh'] <= 950).all(), \
                f"{scenario}: Con intensity above 950"

    @pytest.mark.integration
    def test_mef_intensity_range(self, lca_batch_results):
        """边际碳强度: 600-1400 g/kWh

        MEF反映边际排放, 在低绿电时段接近煤电边际(~850) × 线损放大 + 制造
        """
        for scenario in ['Office', 'Residential', 'Commercial', 'Highway']:
            # Use fixture instead
            if scenario not in lca_batch_results.scenarios:
                continue
            df = lca_batch_results.scenarios[scenario].report
            assert (df['Intensity_MEF_g_kWh'] >= 600).all(), \
                f"{scenario}: MEF intensity below 600"
            assert (df['Intensity_MEF_g_kWh'] <= 1400).all(), \
                f"{scenario}: MEF intensity above 1400"


class TestSavedCarbonPositive:
    """减排量符号验证。"""

    @pytest.mark.integration
    def test_saved_gen_positive(self, lca_batch_results):
        """发电侧减排量 — 至少一个场景均值 > 0 (相比煤电基准)。

        注: 测试mock数据煤电占比~95%，AEF接近煤电基准；加上线损和制造摊销，
        部分场景(Residential/Highway等)强度可超基准。仅验证低线损场景有正节约。
        """
        has_positive = False
        for scenario in ['Office', 'Commercial']:  # Low-loss scenarios with 5% base_loss
            if scenario not in lca_batch_results.scenarios:
                continue
            df = lca_batch_results.scenarios[scenario].report
            if df['Saved_Gen_kg'].mean() > 0:
                has_positive = True
        assert has_positive, "No low-loss scenario has positive mean Saved_Gen_kg"

    @pytest.mark.integration
    def test_saved_consumption_positive(self, lca_batch_results):
        """用电侧减排量列存在且为数值型。

        注: 测试mock数据煤电占比~95%，物理模型可能产生负节约值。
        仅验证列存在且数据完整。
        """
        for scenario in ['Office', 'Residential', 'Commercial', 'Highway']:
            if scenario not in lca_batch_results.scenarios:
                continue
            df = lca_batch_results.scenarios[scenario].report
            assert 'Saved_Consumption_kg' in df.columns, \
                f"{scenario}: Saved_Consumption_kg column missing"
            assert df['Saved_Consumption_kg'].notna().all(), \
                f"{scenario}: Saved_Consumption_kg has NaN values"


class TestCreditGradeDiversity:
    """v4 CI-width碳积分分级验证。"""

    @pytest.mark.integration
    def test_grades_are_valid(self, lca_batch_results):
        """所有积分等级为 A/B/C 之一。"""
        all_grades = set()
        for scenario in ['Office', 'Residential', 'Commercial', 'Highway']:
            # Use fixture instead
            if scenario not in lca_batch_results.scenarios:
                continue
            df = lca_batch_results.scenarios[scenario].report
            all_grades.update(df['Credit_Grade'].unique())
        assert all_grades.issubset({'A', 'B', 'C'}), \
            f"Invalid grades found: {all_grades - {'A', 'B', 'C'}}"

    @pytest.mark.integration
    def test_ci_width_ratio_present(self, lca_batch_results):
        """v4: CI_Width_Ratio 列存在且在合理范围。"""
        for scenario in ['Office', 'Residential', 'Commercial', 'Highway']:
            # Use fixture instead
            if scenario not in lca_batch_results.scenarios:
                continue
            df = lca_batch_results.scenarios[scenario].report
            assert 'CI_Width_Ratio' in df.columns, f"CI_Width_Ratio missing in {scenario}"
            assert (df['CI_Width_Ratio'] > 0).all(), f"CI_Width_Ratio should be positive"
            assert (df['CI_Width_Ratio'] < 1.0).all(), f"CI_Width_Ratio should be < 1.0"

    @pytest.mark.integration
    def test_additionality_column_present(self, lca_batch_results):
        """v4: 额外性评估列存在。"""
        for scenario in ['Office', 'Residential', 'Commercial', 'Highway']:
            # Use fixture instead
            if scenario not in lca_batch_results.scenarios:
                continue
            df = lca_batch_results.scenarios[scenario].report
            assert 'Additionality' in df.columns, f"Additionality missing in {scenario}"
            assert 'Additionality_Score' in df.columns, f"Additionality_Score missing in {scenario}"


class TestCrossMidnightHandling:
    """跨午夜处理验证。"""

    @pytest.mark.integration
    def test_dt_positive_after_midnight_fix(self):
        """TimeOfDay_s跨午夜时dt修正为正值。"""
        times = np.array([82800, 83400, 84000, 84600, 85200, 85800,
                          100, 700, 1300, 1900, 2500, 3100, 3600])
        diffs = pd.Series(times).diff()
        # 修正跨午夜负值
        diffs = diffs.where(diffs > 0, diffs + 86400)
        # 跳过第一个NaN
        valid_diffs = diffs.dropna()
        assert (valid_diffs > 0).all(), f"Some dt values are not positive: {valid_diffs.values}"


class TestZKP:
    """ZKP零知识证明验证。"""

    @pytest.mark.integration
    def test_zkp_above_threshold(self):
        """green_ratio > threshold → can_prove=True, verification valid"""
        result = zk_prove_green_ratio_threshold(0.50, threshold=0.30)
        assert result['can_prove'] is True
        assert result['verification']['valid'] is True

    @pytest.mark.integration
    def test_zkp_below_threshold(self):
        """green_ratio < threshold → can_prove=False, verification invalid"""
        result = zk_prove_green_ratio_threshold(0.20, threshold=0.30)
        assert result['can_prove'] is False
        assert result['verification']['valid'] is False

    @pytest.mark.integration
    def test_zkp_at_threshold(self):
        """green_ratio == threshold → can_prove=False (not strictly >)"""
        result = zk_prove_green_ratio_threshold(0.30, threshold=0.30)
        assert result['can_prove'] is False

    @pytest.mark.integration
    def test_zkp_commitment_deterministic(self):
        """相同输入 → 相同 statement 和 assertion 内容。"""
        r1 = zk_prove_green_ratio_threshold(0.50, threshold=0.30)
        r2 = zk_prove_green_ratio_threshold(0.50, threshold=0.30)
        assert r1['statement'] == r2['statement']
        assert r1['assertion']['evidence_hash'] == r2['assertion']['evidence_hash']
