"""Tests for run_batch_lca — new engine entry point with Protocol injection."""
from __future__ import annotations

from unittest.mock import Mock

import pandas as pd
import pytest

from carbon_trust.engine.batch_engine import run_batch_lca
from carbon_trust.engine.contracts import BatchLcaResult, ScenarioResult


@pytest.fixture
def sample_cef_curve() -> pd.DataFrame:
    """24-row hourly CEF curve for testing."""
    return pd.DataFrame({
        'Hour': list(range(24)),
        'CEF_Gen_g_kWh': [500.0] * 24,
        'CEF_Consumption_g_kWh': [450.0] * 24,
        'CEF_MEF_g_kWh': [520.0] * 24,
        'T2M': [25.0] * 24,
        'Load_Factor': [0.5] * 24,
        'Green_Ratio': [0.2] * 24,
        'CF_Coal_Frac': [0.7] * 24,
        'CF_Gas_Frac': [0.15] * 24,
        'CF_Nuclear_Frac': [0.05] * 24,
        'CF_Hydro_Frac': [0.05] * 24,
        'CF_Wind_Frac': [0.03] * 24,
        'CF_Solar_Frac': [0.02] * 24,
    })


@pytest.fixture
def mock_grader() -> Mock:
    """Mock CreditGrader protocol."""
    grader = Mock()
    grader.grade.return_value = Mock(
        grade='A',
        factor=1.0,
        ci_width_ratio=0.1,
        credited_kg=1.5,
    )
    grader.apply_ranking_overlay.return_value = (['A'], [1.0])
    return grader


@pytest.fixture
def mock_assessor() -> Mock:
    """Mock AdditionalityAssessor protocol."""
    assessor = Mock()
    assessor.assess.return_value = Mock(
        is_additional=True,
        score=3,
    )
    return assessor


@pytest.fixture
def mock_registry() -> Mock:
    """Mock CreditRegistry protocol."""
    registry = Mock()
    registry.generate_id.return_value = Mock(
        credit_id='test-id-123',
        credited_kg=0.0,
        grade='',
    )
    return registry


@pytest.fixture
def mock_chain_builder() -> Mock:
    """Mock HashChainBuilder protocol."""
    builder = Mock()
    # Return hash chain matching the number of episodes passed to build()
    builder.build.side_effect = lambda episodes, accounting_date='': [
        f'hash_{i}' for i in range(len(episodes))
    ]
    return builder


class TestRunBatchLcaSignature:
    """Tests for run_batch_lca function signature and return type."""

    def test_function_exists(self):
        """run_batch_lca is importable from engine.batch_engine."""
        from engine.batch_engine import run_batch_lca
        assert callable(run_batch_lca)

    def test_returns_batch_lca_result(
        self,
        sample_cef_curve,
        mock_grader,
        mock_assessor,
        mock_registry,
        mock_chain_builder,
        tmp_path,
        monkeypatch,
    ):
        """run_batch_lca returns BatchLcaResult (not None)."""
        # Create a minimal test dataset
        monkeypatch.chdir(tmp_path)
        data_dir = tmp_path / 'data'
        data_dir.mkdir()

        # Create minimal Office dataset (1 episode, 2 rows)
        office_csv = data_dir / 'EV_Dataset_Office.csv'
        pd.DataFrame({
            'Episode_ID': [1, 1],
            'TimeOfDay_s': [0, 60],
            'Power_kW': [7.0, 7.0],
            'Current_A': [32.0, 32.0],
            'Charger_Type_Code': [1, 1],
            'Rated_Power_kW': [7.4, 7.4],
            'SOC_percent': [20, 25],
        }).to_csv(office_csv, index=False)

        result = run_batch_lca(
            sample_cef_curve,
            accounting_date='2025-06-15',
            grader=mock_grader,
            assessor=mock_assessor,
            registry=mock_registry,
            chain_builder=mock_chain_builder,
            scenarios=['Office'],
            run_sensitivity=False,
        )

        assert isinstance(result, BatchLcaResult)
        assert result.accounting_date == '2025-06-15'
        assert 'Office' in result.scenarios

    def test_does_not_write_csv_files(
        self,
        sample_cef_curve,
        mock_grader,
        mock_assessor,
        mock_registry,
        mock_chain_builder,
        tmp_path,
        monkeypatch,
    ):
        """run_batch_lca does NOT write LCA_Result_*.csv files."""
        monkeypatch.chdir(tmp_path)
        data_dir = tmp_path / 'data'
        data_dir.mkdir()

        office_csv = data_dir / 'EV_Dataset_Office.csv'
        pd.DataFrame({
            'Episode_ID': [1, 1],
            'TimeOfDay_s': [0, 60],
            'Power_kW': [7.0, 7.0],
            'Current_A': [32.0, 32.0],
            'Charger_Type_Code': [1, 1],
            'Rated_Power_kW': [7.4, 7.4],
            'SOC_percent': [20, 25],
        }).to_csv(office_csv, index=False)

        run_batch_lca(
            sample_cef_curve,
            accounting_date='2025-06-15',
            grader=mock_grader,
            assessor=mock_assessor,
            registry=mock_registry,
            chain_builder=mock_chain_builder,
            scenarios=['Office'],
            run_sensitivity=False,
        )

        # Should NOT create CSV files
        csv_files = list(tmp_path.glob('LCA_Result_*.csv'))
        assert len(csv_files) == 0, f"run_batch_lca should not write CSV, found: {csv_files}"


class TestRunBatchLcaScenarioResult:
    """Tests for ScenarioResult structure within BatchLcaResult."""

    def test_scenario_result_has_required_fields(
        self,
        sample_cef_curve,
        mock_grader,
        mock_assessor,
        mock_registry,
        mock_chain_builder,
        tmp_path,
        monkeypatch,
    ):
        """ScenarioResult contains all required fields."""
        monkeypatch.chdir(tmp_path)
        data_dir = tmp_path / 'data'
        data_dir.mkdir()

        office_csv = data_dir / 'EV_Dataset_Office.csv'
        pd.DataFrame({
            'Episode_ID': [1, 1],
            'TimeOfDay_s': [0, 60],
            'Power_kW': [7.0, 7.0],
            'Current_A': [32.0, 32.0],
            'Charger_Type_Code': [1, 1],
            'Rated_Power_kW': [7.4, 7.4],
            'SOC_percent': [20, 25],
        }).to_csv(office_csv, index=False)

        result = run_batch_lca(
            sample_cef_curve,
            accounting_date='2025-06-15',
            grader=mock_grader,
            assessor=mock_assessor,
            registry=mock_registry,
            chain_builder=mock_chain_builder,
            scenarios=['Office'],
            run_sensitivity=False,
        )

        sr = result.scenarios['Office']
        assert isinstance(sr, ScenarioResult)
        assert sr.name == 'Office'
        assert isinstance(sr.report, pd.DataFrame)
        assert isinstance(sr.hash_chain, list)
        assert isinstance(sr.total_energy_kwh, float)
        assert isinstance(sr.total_carbon_kg, float)
        assert isinstance(sr.avg_intensity_g_kwh, float)
        assert isinstance(sr.credited_kg, float)
        assert isinstance(sr.grade_counts, dict)
        assert isinstance(sr.additionality_passed, int)


class TestRunBatchLcaProtocolInjection:
    """Tests for Protocol parameter injection."""

    def test_calls_grader_grade(
        self,
        sample_cef_curve,
        mock_grader,
        mock_assessor,
        mock_registry,
        mock_chain_builder,
        tmp_path,
        monkeypatch,
    ):
        """run_batch_lca calls grader.grade() for each episode."""
        monkeypatch.chdir(tmp_path)
        data_dir = tmp_path / 'data'
        data_dir.mkdir()

        office_csv = data_dir / 'EV_Dataset_Office.csv'
        pd.DataFrame({
            'Episode_ID': [1, 1],
            'TimeOfDay_s': [0, 60],
            'Power_kW': [7.0, 7.0],
            'Current_A': [32.0, 32.0],
            'Charger_Type_Code': [1, 1],
            'Rated_Power_kW': [7.4, 7.4],
            'SOC_percent': [20, 25],
        }).to_csv(office_csv, index=False)

        run_batch_lca(
            sample_cef_curve,
            accounting_date='2025-06-15',
            grader=mock_grader,
            assessor=mock_assessor,
            registry=mock_registry,
            chain_builder=mock_chain_builder,
            scenarios=['Office'],
            run_sensitivity=False,
        )

        # grader.grade should have been called
        assert mock_grader.grade.called

    def test_calls_chain_builder_build(
        self,
        sample_cef_curve,
        mock_grader,
        mock_assessor,
        mock_registry,
        mock_chain_builder,
        tmp_path,
        monkeypatch,
    ):
        """run_batch_lca calls chain_builder.build() to create hash chain."""
        monkeypatch.chdir(tmp_path)
        data_dir = tmp_path / 'data'
        data_dir.mkdir()

        office_csv = data_dir / 'EV_Dataset_Office.csv'
        pd.DataFrame({
            'Episode_ID': [1, 1],
            'TimeOfDay_s': [0, 60],
            'Power_kW': [7.0, 7.0],
            'Current_A': [32.0, 32.0],
            'Charger_Type_Code': [1, 1],
            'Rated_Power_kW': [7.4, 7.4],
            'SOC_percent': [20, 25],
        }).to_csv(office_csv, index=False)

        run_batch_lca(
            sample_cef_curve,
            accounting_date='2025-06-15',
            grader=mock_grader,
            assessor=mock_assessor,
            registry=mock_registry,
            chain_builder=mock_chain_builder,
            scenarios=['Office'],
            run_sensitivity=False,
        )

        # chain_builder.build should have been called
        assert mock_chain_builder.build.called
