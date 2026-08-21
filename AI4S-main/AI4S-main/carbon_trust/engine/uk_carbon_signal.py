from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

import numpy as np
import pandas as pd

from carbon_trust.engine.carbon_corrector import HybridCarbonModel, LinearCorrector
from carbon_trust.engine.feature_builder import build_features
from carbon_trust.engine.uk_mef import estimate_uk_mef
from carbon_trust.engine.uk_physical_models import (
    NESO_DIRECT_CEF,
    UK_FUEL_LIFECYCLE_CEF,
    run_physical_model,
)
from infrastructure.data_sources.uk_data_loader import load_uk_unified

logger = logging.getLogger(__name__)

UK_BASELINE_CI = 154.0
UK_GRID_LOSS_BASE = 0.04
UK_COAL_REFERENCE_CEF = 852.5


@dataclass
class UKCarbonSignalConfig:
    model_path: str = "models/uk_carbon_corrector.json"
    unified_dataset_path: str = "data/uk_aligned/uk_unified_edinburgh_2022-01-01_2024-12-31.csv"


def circular_smooth(values: np.ndarray, sigma: float = 1.5) -> np.ndarray:
    if len(values) <= 3:
        return values.copy()
    kernel_half = max(1, int(sigma * 2))
    x = np.arange(-kernel_half, kernel_half + 1)
    kernel = np.exp(-0.5 * (x / sigma) ** 2)
    kernel /= kernel.sum()
    padded = np.concatenate([values[-kernel_half:], values, values[:kernel_half]])
    return np.convolve(padded, kernel, mode="valid")


class UKCarbonSignalProvider:
    def __init__(self, config: Optional[UKCarbonSignalConfig] = None):
        self.config = config or UKCarbonSignalConfig()
        self._carbon_db: Optional[pd.DataFrame] = None
        self._hybrid_model: Optional[HybridCarbonModel] = None
        self._load_model()

    def _load_model(self) -> None:
        if os.path.exists(self.config.model_path):
            self._hybrid_model = HybridCarbonModel(LinearCorrector())
            self._hybrid_model.load(self.config.model_path)
            logger.info("Loaded hybrid model from %s", self.config.model_path)
        else:
            logger.warning("Hybrid model not found at %s, using NESO actual only", self.config.model_path)
            self._hybrid_model = None

        if os.path.exists(self.config.unified_dataset_path):
            df = load_uk_unified(self.config.unified_dataset_path).reset_index()
            df = self._normalize_fuel_mix_columns(df)
            df = run_physical_model(df)
            feat = build_features(df)
            feat["timestamp"] = pd.to_datetime(df["timestamp"], utc=True).reset_index(drop=True)

            if self._hybrid_model:
                feat["ci_hybrid"] = self._hybrid_model.predict_corrected_ci(feat)

            feat["lifecycle_delta"] = df.apply(self._compute_lifecycle_delta, axis=1)
            self._carbon_db = feat
            logger.info("Loaded carbon database: %d records (lifecycle correction applied)", len(feat))
        else:
            logger.warning("Unified dataset not found at %s", self.config.unified_dataset_path)

    @staticmethod
    def _normalize_fuel_mix_columns(df: pd.DataFrame) -> pd.DataFrame:
        out = df.copy()
        for fuel in NESO_DIRECT_CEF:
            fuel_col = f"fuel_{fuel}"
            pct_col = f"{fuel}_pct"
            if fuel_col not in out.columns and pct_col in out.columns:
                out[fuel_col] = out[pct_col]
            if pct_col not in out.columns and fuel_col in out.columns:
                out[pct_col] = out[fuel_col]
        return out

    @staticmethod
    def _compute_lifecycle_delta(row: pd.Series) -> float:
        delta = 0.0
        for fuel, direct in NESO_DIRECT_CEF.items():
            lifecycle = UK_FUEL_LIFECYCLE_CEF[fuel]
            pct = row.get(f"fuel_{fuel}", row.get(f"{fuel}_pct", 0.0))
            pct = 0.0 if pd.isna(pct) else float(pct)
            delta += pct * (lifecycle - direct) / 100.0
        return delta

    def get_ci_for_period(self, timestamp: datetime) -> dict:
        if self._carbon_db is None:
            return {"ci_actual": UK_BASELINE_CI, "ci_physical": UK_BASELINE_CI, "ci_hybrid": UK_BASELINE_CI}

        ts = pd.Timestamp(timestamp, tz="UTC") if pd.Timestamp(timestamp).tzinfo is None else pd.Timestamp(timestamp).tz_convert("UTC")
        ts_aligned = ts.floor("30min")

        matches = self._carbon_db[self._carbon_db["timestamp"] == ts_aligned]
        if matches.empty:
            diffs = (self._carbon_db["timestamp"] - ts_aligned).abs()
            row = self._carbon_db.loc[diffs.idxmin()]
        else:
            row = matches.iloc[0]

        result = {
            "ci_actual": row.get("target_direct", row.get("ci_actual", UK_BASELINE_CI)),
            "ci_physical": row.get("phys_ci", UK_BASELINE_CI),
            "ci_hybrid": row.get("ci_hybrid", row.get("target_direct", UK_BASELINE_CI)),
            "temperature": row.get("temperature", 10.0),
            "wind_speed": row.get("wind_speed_10m", 5.0),
        }

        delta = row.get("lifecycle_delta", 0.0)
        if pd.isna(delta):
            delta = 0.0

        if pd.notna(result["ci_hybrid"]):
            ci_gen = result["ci_hybrid"] + delta
            ci_source = "hybrid_lifecycle"
            ci_con = ci_gen * 0.88
        elif pd.notna(result["ci_actual"]):
            ci_gen = result["ci_actual"] + delta
            ci_source = "neso_lifecycle"
            ci_con = ci_gen * (1 - UK_GRID_LOSS_BASE)
        else:
            ci_gen = result["ci_physical"] + delta
            ci_source = "physical_lifecycle"
            ci_con = ci_gen * (1 - UK_GRID_LOSS_BASE)

        result["ci_gen"] = ci_gen
        result["ci_con"] = ci_con
        result["ci_mef"] = estimate_uk_mef(ci_gen)
        result["ci_source"] = ci_source
        result["green_ratio"] = max(0.0, 1 - ci_gen / UK_COAL_REFERENCE_CEF)
        return result

    def get_ci_curve_for_day(self, date: str, sigma: float = 1.5) -> pd.DataFrame:
        if self._carbon_db is None or self._carbon_db.empty:
            return pd.DataFrame()

        target_date = pd.Timestamp(date, tz="UTC")
        next_date = target_date + pd.Timedelta(days=1)
        day_data = self._carbon_db[
            (self._carbon_db["timestamp"] >= target_date) &
            (self._carbon_db["timestamp"] < next_date)
        ].copy()
        if day_data.empty:
            return pd.DataFrame()

        day_data = day_data.sort_values("timestamp").reset_index(drop=True)
        n = len(day_data)
        ci_col = "ci_hybrid" if "ci_hybrid" in day_data.columns else "target_direct"
        ci_raw = day_data[ci_col].values if ci_col in day_data.columns else np.full(n, UK_BASELINE_CI)
        if "lifecycle_delta" in day_data.columns:
            ci_raw = ci_raw + day_data["lifecycle_delta"].fillna(0).values
        ci_raw = pd.Series(ci_raw).ffill().bfill().values
        ci_smoothed = circular_smooth(ci_raw, sigma=sigma)

        result = pd.DataFrame({
            "timestamp": day_data["timestamp"].values,
            "ci_raw": ci_raw,
            "ci_smoothed": ci_smoothed,
            "green_ratio": np.clip(1.0 - ci_smoothed / UK_COAL_REFERENCE_CEF, 0.0, 1.0),
        })
        if "phys_ci" in day_data.columns:
            result["ci_physical"] = day_data["phys_ci"].values
        if "temperature" in day_data.columns:
            result["temperature"] = day_data["temperature"].values
        return result

    def get_ci_for_period_smoothed(self, timestamp: datetime, sigma: float = 1.5) -> dict:
        date_str = pd.Timestamp(timestamp).strftime("%Y-%m-%d")
        curve = self.get_ci_curve_for_day(date_str, sigma=sigma)
        if curve.empty:
            return self.get_ci_for_period(timestamp)

        ts_target = pd.Timestamp(timestamp, tz="UTC") if pd.Timestamp(timestamp).tzinfo is None else pd.Timestamp(timestamp).tz_convert("UTC")
        ts_target = ts_target.floor("30min")
        diffs = (curve["timestamp"] - ts_target).abs()
        row = curve.loc[diffs.idxmin()]
        ci_gen = float(row["ci_smoothed"])
        return {
            "ci_gen": ci_gen,
            "ci_con": ci_gen * 0.88,
            "ci_mef": estimate_uk_mef(ci_gen),
            "ci_physical": float(row.get("ci_physical", ci_gen)),
            "ci_actual": float(row.get("ci_raw", ci_gen)),
            "temperature": float(row.get("temperature", 10.0)),
            "green_ratio": float(row["green_ratio"]),
            "ci_source": "hybrid_smoothed",
        }

    def lookup_ci(self, ci_df: Optional[pd.DataFrame], timestamp: datetime) -> dict:
        if ci_df is not None and "timestamp" in ci_df.columns:
            ts_pd = pd.Timestamp(timestamp)
            ts_aligned = ts_pd.tz_localize("UTC").floor("30min") if ts_pd.tzinfo is None else ts_pd.tz_convert("UTC").floor("30min")
            mask = (ci_df["timestamp"] >= ts_aligned) & (ci_df["timestamp"] < ts_aligned + pd.Timedelta(minutes=30))
            matches = ci_df[mask]
            if not matches.empty:
                ci_val = float(matches.iloc[0].get("intensity", matches.iloc[0].get("intensity_actual", UK_BASELINE_CI)))
                return {
                    "ci_gen": ci_val,
                    "ci_con": ci_val * (1 - UK_GRID_LOSS_BASE),
                    "ci_mef": estimate_uk_mef(ci_val, matches.iloc[0]),
                    "temperature": 10.0,
                    "ci_source": "neso_actual",
                    "green_ratio": max(0.0, 1 - ci_val / UK_COAL_REFERENCE_CEF),
                }

        result = self.get_ci_for_period(timestamp)
        if result.get("ci_source"):
            return result
        return {
            "ci_gen": UK_BASELINE_CI,
            "ci_con": UK_BASELINE_CI * (1 - UK_GRID_LOSS_BASE),
            "ci_mef": estimate_uk_mef(UK_BASELINE_CI),
            "temperature": 10.0,
            "ci_source": "fallback",
            "green_ratio": max(0.0, 1 - UK_BASELINE_CI / UK_COAL_REFERENCE_CEF),
        }
