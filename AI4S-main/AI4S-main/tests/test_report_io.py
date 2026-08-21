"""Tests for engine/report_io.py — CSV writing and console reporting."""
from __future__ import annotations

import os
import tempfile
from io import StringIO
from unittest.mock import patch

import pandas as pd
import pytest

from carbon_trust.engine.contracts import ScenarioResult
from carbon_trust.engine.report_io import write_csv_results, print_console_report


@pytest.fixture
def sample_scenario_result() -> ScenarioResult:
    """Create a minimal ScenarioResult for testing."""
    report = pd.DataFrame({
        'Episode_ID': [1, 2, 3],
        'Energy_kWh': [10.0, 15.0, 20.0],
        'Con_Carbon_kg': [5.0, 7.5, 10.0],
        'Intensity_Consumption_g_kWh': [500.0, 500.0, 500.0],
        'Intensity_MEF_g_kWh': [520.0, 520.0, 520.0],
        'Credit_Grade': ['A', 'B', 'C'],
        'Credited_kg': [1.0, 0.5, 0.0],
        'CF_Coal_Pct': [70.0, 70.0, 70.0],
        'CF_Renewable_Pct': [20.0, 20.0, 20.0],
        'Avg_Green': [0.2, 0.2, 0.2],
    })
    return ScenarioResult(
        name='Office',
        report=report,
        hash_chain=['abc123', 'def456'],
        total_energy_kwh=45.0,
        total_carbon_kg=22.5,
        avg_intensity_g_kwh=500.0,
        credited_kg=1.5,
        grade_counts={'A': 1, 'B': 1, 'C': 1},
        additionality_passed=2,
    )


class TestWriteCsvResults:
    """Tests for write_csv_results function."""

    def test_writes_csv_to_specified_directory(self, sample_scenario_result, tmp_path):
        """CSV file is created in the specified output directory."""
        write_csv_results(sample_scenario_result, out_dir=str(tmp_path))

        expected_path = tmp_path / "LCA_Result_Office.csv"
        assert expected_path.exists(), f"CSV not found at {expected_path}"

    def test_csv_content_matches_report_dataframe(self, sample_scenario_result, tmp_path):
        """CSV content matches the report DataFrame exactly."""
        write_csv_results(sample_scenario_result, out_dir=str(tmp_path))

        csv_path = tmp_path / "LCA_Result_Office.csv"
        loaded_df = pd.read_csv(csv_path)

        pd.testing.assert_frame_equal(
            loaded_df,
            sample_scenario_result.report,
            check_exact=True,
        )

    def test_csv_has_no_index_column(self, sample_scenario_result, tmp_path):
        """CSV is written without row index (index=False)."""
        write_csv_results(sample_scenario_result, out_dir=str(tmp_path))

        csv_path = tmp_path / "LCA_Result_Office.csv"
        with open(csv_path, 'r') as f:
            first_line = f.readline()

        # Should not start with index column
        assert not first_line.startswith(','), "CSV appears to have index column"

    def test_default_out_dir_is_current_directory(self, sample_scenario_result, tmp_path, monkeypatch):
        """When out_dir is not specified, defaults to current directory."""
        monkeypatch.chdir(tmp_path)

        write_csv_results(sample_scenario_result)

        expected_path = tmp_path / "LCA_Result_Office.csv"
        assert expected_path.exists()


class TestPrintConsoleReport:
    """Tests for print_console_report function."""

    def test_prints_scenario_name(self, sample_scenario_result, capsys):
        """Console report includes scenario name."""
        print_console_report(sample_scenario_result)

        captured = capsys.readouterr()
        assert 'Office' in captured.out, "Scenario name not in output"

    def test_prints_total_energy_and_carbon(self, sample_scenario_result, capsys):
        """Console report includes total energy and carbon aggregates."""
        print_console_report(sample_scenario_result)

        captured = capsys.readouterr()
        assert '45.0' in captured.out or '45' in captured.out, "Total energy not in output"
        assert '22.5' in captured.out or '22' in captured.out, "Total carbon not in output"

    def test_prints_grade_distribution(self, sample_scenario_result, capsys):
        """Console report includes grade counts (A/B/C)."""
        print_console_report(sample_scenario_result)

        captured = capsys.readouterr()
        # Should mention grade counts
        assert 'A' in captured.out and 'B' in captured.out and 'C' in captured.out

    def test_prints_best_and_worst_episodes(self, sample_scenario_result, capsys):
        """Console report includes best/worst episode highlights."""
        print_console_report(sample_scenario_result)

        captured = capsys.readouterr()
        # Should have low-carbon champion and high-carbon warning
        assert '低碳冠军' in captured.out or 'champion' in captured.out.lower()
        assert '高碳预警' in captured.out or 'warning' in captured.out.lower()

    def test_no_exception_on_empty_report(self, tmp_path):
        """print_console_report handles empty report gracefully."""
        empty_report = pd.DataFrame()
        empty_result = ScenarioResult(
            name='Empty',
            report=empty_report,
            hash_chain=[],
            total_energy_kwh=0.0,
            total_carbon_kg=0.0,
            avg_intensity_g_kwh=0.0,
            credited_kg=0.0,
            grade_counts={'A': 0, 'B': 0, 'C': 0},
            additionality_passed=0,
        )

        # Should not raise
        print_console_report(empty_result)
