from __future__ import annotations

import pandas as pd

from carbon_trust.engine.uk_carbon_signal import UKCarbonSignalConfig, UKCarbonSignalProvider


def _write_unified_csv(path, use_pct: bool = False):
    rows = [
        {
            "timestamp": "2024-01-01T00:00:00Z",
            "ci_actual": 100.0,
            "WS10M": 5.0,
            "WS50M": 7.0,
            "T2M": 12.0,
            "ALLSKY_SFC_SW_DWN": 0.0,
            "CLRSKY_SFC_SW_DWN": 0.0,
            "CLOUD_AMT": 50.0,
            "RH2M": 70.0,
            "PS": 101.0,
            "WD10M": 180.0,
            "gas_pct" if use_pct else "fuel_gas": 40.0,
            "wind_pct" if use_pct else "fuel_wind": 60.0,
        },
        {
            "timestamp": "2024-01-01T00:30:00Z",
            "ci_actual": 120.0,
            "WS10M": 6.0,
            "WS50M": 8.0,
            "T2M": 11.0,
            "ALLSKY_SFC_SW_DWN": 0.0,
            "CLRSKY_SFC_SW_DWN": 0.0,
            "CLOUD_AMT": 60.0,
            "RH2M": 72.0,
            "PS": 101.0,
            "WD10M": 185.0,
            "gas_pct" if use_pct else "fuel_gas": 50.0,
            "wind_pct" if use_pct else "fuel_wind": 50.0,
        },
    ]
    pd.DataFrame(rows).to_csv(path, index=False)


def test_provider_builds_from_fuel_columns(tmp_path):
    csv_path = tmp_path / "uk_unified.csv"
    _write_unified_csv(csv_path, use_pct=False)
    provider = UKCarbonSignalProvider(UKCarbonSignalConfig(model_path=str(tmp_path / "missing.json"), unified_dataset_path=str(csv_path)))
    out = provider.get_ci_for_period(pd.Timestamp("2024-01-01T00:00:00Z"))
    assert {"ci_gen", "ci_con", "ci_mef", "temperature", "green_ratio", "ci_source"}.issubset(out.keys())
    assert out["ci_gen"] > 0


def test_provider_normalizes_pct_columns(tmp_path):
    csv_path = tmp_path / "uk_unified_pct.csv"
    _write_unified_csv(csv_path, use_pct=True)
    provider = UKCarbonSignalProvider(UKCarbonSignalConfig(model_path=str(tmp_path / "missing.json"), unified_dataset_path=str(csv_path)))
    out = provider.get_ci_for_period(pd.Timestamp("2024-01-01T00:30:00Z"))
    assert out["ci_gen"] > 0
