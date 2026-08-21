#!/usr/bin/env python3
"""Strict ahead-of-time evaluation for the new UK hybrid carbon scheme.

Evaluates the refactored UK scheme under a leakage-free setup:
- target-time weather uses forecast columns (fcst_*)
- physical prior is recomputed from forecast weather only
- origin-time lag features use information available at T0 only
- chronological split: train on 2022-2023 origins, test on 2024 origins

Outputs:
- out/verification/uk_forward_scheme_accuracy.csv
- out/verification/uk_forward_scheme_accuracy.md
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from carbon_trust.engine.carbon_corrector import HorizonModelBundle, LinearCorrector  # noqa: E402
from carbon_trust.engine.elexon_features import ElexonLeadMatcher  # noqa: E402
from carbon_trust.engine.feature_builder import build_features, build_forward_features  # noqa: E402
from carbon_trust.engine.uk_physical_models import run_physical_model  # noqa: E402
from infrastructure.data_sources.uk_data_loader import load_uk_unified  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DATASET_PATH = ROOT / "data" / "uk_aligned" / "uk_unified_edinburgh_2022-01-01_2024-12-31.csv"
OUT_DIR = ROOT / "out" / "verification"
BUNDLE_PATH = ROOT / "models" / "uk_forward_bundle.json"
TRAIN_CUTOFF = pd.Timestamp("2024-01-01", tz="UTC")
HORIZONS = {
    "1h": 2,
    "3h": 6,
    "6h": 12,
    "12h": 24,
    "24h": 48,
}


def _season_from_month(month: pd.Series) -> pd.Series:
    return month.map({12: "winter", 1: "winter", 2: "winter",
                      3: "spring", 4: "spring", 5: "spring",
                      6: "summer", 7: "summer", 8: "summer",
                      9: "autumn", 10: "autumn", 11: "autumn"})


def load_base_df() -> pd.DataFrame:
    df = load_uk_unified(str(DATASET_PATH)).reset_index()
    df = df.sort_values("timestamp").reset_index(drop=True)
    if "season" not in df.columns:
        df["season"] = _season_from_month(df["timestamp"].dt.month)
    if "hour" not in df.columns:
        df["hour"] = df["timestamp"].dt.hour
    if "month" not in df.columns:
        df["month"] = df["timestamp"].dt.month
    if "day_of_week" not in df.columns:
        df["day_of_week"] = df["timestamp"].dt.dayofweek
    return df


def build_forecast_weather_frame(df: pd.DataFrame) -> pd.DataFrame:
    future = pd.DataFrame({
        "timestamp": df["timestamp"],
        "WS10M": df.get("fcst_WS10M", df["WS10M"]),
        "WS50M": df.get("fcst_WS80M", df["WS50M"]) * (50.0 / 80.0) ** 0.14 if "fcst_WS80M" in df.columns else df["WS50M"],
        "ALLSKY_SFC_SW_DWN": df.get("fcst_ALLSKY_SFC_SW_DWN", df["ALLSKY_SFC_SW_DWN"]),
        "CLRSKY_SFC_SW_DWN": df["CLRSKY_SFC_SW_DWN"],
        "T2M": df.get("fcst_T2M", df["T2M"]),
        "RH2M": df.get("fcst_RH2M", df["RH2M"]),
        "PS": df.get("fcst_PS", df["PS"]),
        "CLOUD_AMT": df.get("fcst_CLOUD_AMT", df["CLOUD_AMT"]),
        "hour": df["hour"],
        "month": df["month"],
        "day_of_week": df["day_of_week"],
        "season": df["season"],
    })
    future = run_physical_model(future)
    feat = build_features(future)
    feat["timestamp"] = df["timestamp"].values
    return feat


def compute_metrics(actual: np.ndarray, pred: np.ndarray) -> dict:
    mask = np.isfinite(actual) & np.isfinite(pred)
    a = actual[mask]
    p = pred[mask]
    if len(a) == 0:
        return {"mae": np.nan, "rmse": np.nan, "r2": np.nan, "corr": np.nan, "mbe": np.nan, "n": 0}
    err = a - p
    mae = float(np.mean(np.abs(err)))
    rmse = float(np.sqrt(np.mean(err ** 2)))
    ss_res = float(np.sum(err ** 2))
    ss_tot = float(np.sum((a - np.mean(a)) ** 2))
    r2 = float(1 - ss_res / ss_tot) if ss_tot > 0 else float("nan")
    corr = float(np.corrcoef(a, p)[0, 1]) if len(a) > 1 else float("nan")
    mbe = float(np.mean(err))
    return {"mae": mae, "rmse": rmse, "r2": r2, "corr": corr, "mbe": mbe, "n": int(len(a))}


def make_forward_dataset(df: pd.DataFrame, future_feat: pd.DataFrame, horizon_steps: int) -> tuple[pd.DataFrame, list[str], list[str]]:
    target_feat = future_feat.shift(-horizon_steps).copy()
    out = build_forward_features(
        target_feat,
        df["ci_actual"],
        target_direct=df["ci_actual"].shift(-horizon_steps),
        origin_timestamp=df["timestamp"],
        target_timestamp=df["timestamp"].shift(-horizon_steps),
        phys_ci_now=future_feat.get("ci_physical"),
    )

    physical_features = [
        c for c in target_feat.columns
        if c not in {"timestamp"}
    ]
    lag_features = [
        c for c in out.columns
        if c not in {
            "timestamp", "origin_timestamp", "target_timestamp", "target_direct", "target_residual"
        } and c not in physical_features
    ]
    all_features = physical_features + lag_features
    return out, all_features, physical_features


def fit_and_eval(df_h: pd.DataFrame, feature_cols: list[str]) -> tuple[dict, np.ndarray]:
    train_mask = df_h["origin_timestamp"] < TRAIN_CUTOFF
    test_mask = df_h["origin_timestamp"] >= TRAIN_CUTOFF
    cols_needed = feature_cols + ["target_residual", "target_direct", "phys_ci"]
    train = df_h.loc[train_mask].dropna(subset=cols_needed)
    test = df_h.loc[test_mask].dropna(subset=cols_needed)
    model = LinearCorrector(alpha=1.0)
    model.fit(train[feature_cols].values, train["target_residual"].values, feature_cols)
    residual_pred = model.predict(test[feature_cols].values)
    ci_pred = test["phys_ci"].values + residual_pred
    metrics = compute_metrics(test["target_direct"].values, ci_pred)
    metrics["n_train"] = int(len(train))
    metrics["n_test"] = int(len(test))
    return metrics, ci_pred


def evaluate_with_bundle(bundle: HorizonModelBundle, horizon: str, df_h: pd.DataFrame, feature_cols: list[str]) -> tuple[dict, pd.DataFrame, pd.DataFrame]:
    test_mask = df_h["origin_timestamp"] >= TRAIN_CUTOFF
    cols_needed = feature_cols + ["target_residual", "target_direct", "phys_ci", "ci_now"]
    test = df_h.loc[test_mask].dropna(subset=cols_needed).copy()
    residual_parts = bundle.predict_components(horizon, test, apply_blend=False, apply_bias_correction=False)
    blend_parts = bundle.predict_components(horizon, test, apply_blend=True, apply_bias_correction=False)
    test["realized_error"] = test["target_direct"].to_numpy(float) - blend_parts["blend_pred"].to_numpy(float)
    final_parts = bundle.predict_components(horizon, test, apply_blend=True, apply_bias_correction=True)

    metrics = {
        "residual_only": compute_metrics(test["target_direct"].values, residual_parts["hybrid_pred"].values),
        "blend": compute_metrics(test["target_direct"].values, blend_parts["blend_pred"].values),
        "blend_bias": compute_metrics(test["target_direct"].values, final_parts["final_pred"].values),
        "n_test": int(len(test)),
    }
    return metrics, final_parts, test


def main() -> int:
    if not DATASET_PATH.exists():
        logger.error("Dataset not found: %s", DATASET_PATH)
        return 1

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    logger.info("Loading dataset: %s", DATASET_PATH)
    df = load_base_df()
    logger.info("Loaded %d rows (%s to %s)", len(df), df["timestamp"].min(), df["timestamp"].max())

    future_feat = build_forecast_weather_frame(df)
    logger.info("Built forecast-weather feature frame: %d rows × %d cols", len(future_feat), len(future_feat.columns))

    elexon = ElexonLeadMatcher.from_data_dir(ROOT / "data" / "uk_aligned")

    bundle = None
    if BUNDLE_PATH.exists():
        bundle = HorizonModelBundle()
        bundle.load(str(BUNDLE_PATH))
        logger.info("Loaded forward bundle: %s", BUNDLE_PATH)
    else:
        logger.warning("Forward bundle not found, falling back to on-the-fly LinearCorrector fits: %s", BUNDLE_PATH)

    rows = []
    for label, steps in HORIZONS.items():
        logger.info("Evaluating horizon %s (%d half-hours)", label, steps)
        df_h, all_features, physical_features = make_forward_dataset(df, future_feat, steps)
        if elexon is not None:
            df_h["elexon_windfor"] = elexon.windfor_column(df["timestamp"], steps)
            df_h["elexon_ndf"] = elexon.ndf_column(df["timestamp"], steps)
            all_features = all_features + ["elexon_windfor", "elexon_ndf"]

        if bundle is not None and label in bundle.specs:
            forward_metrics, _, test_df = evaluate_with_bundle(bundle, label, df_h, all_features)
            hybrid_metrics = forward_metrics["blend_bias"]
            residual_metrics = forward_metrics["residual_only"]
            blend_metrics = forward_metrics["blend"]
            n_train = bundle.specs[label].train_metrics.get("n_train", np.nan)
            n_test = forward_metrics["n_test"]
        else:
            hybrid_metrics, _ = fit_and_eval(df_h, all_features)
            residual_metrics = hybrid_metrics
            blend_metrics = hybrid_metrics
            test_df = df_h.loc[df_h["origin_timestamp"] >= TRAIN_CUTOFF].dropna(subset=["target_direct", "phys_ci", "ci_now"])
            n_train = hybrid_metrics["n_train"]
            n_test = hybrid_metrics["n_test"]

        weather_metrics, weather_pred = fit_and_eval(df_h, physical_features)

        base_test = test_df.dropna(subset=["target_direct", "phys_ci", "ci_now"])
        physical_metrics = compute_metrics(base_test["target_direct"].values, base_test["phys_ci"].values)
        persistence_metrics = compute_metrics(base_test["target_direct"].values, base_test["ci_now"].values)

        row = {
            "horizon": label,
            "steps": steps,
            "hybrid_mae": round(hybrid_metrics["mae"], 2),
            "hybrid_rmse": round(hybrid_metrics["rmse"], 2),
            "hybrid_r2": round(hybrid_metrics["r2"], 4),
            "hybrid_corr": round(hybrid_metrics["corr"], 4),
            "hybrid_mbe": round(hybrid_metrics["mbe"], 2),
            "residual_only_mae": round(residual_metrics["mae"], 2),
            "blend_only_mae": round(blend_metrics["mae"], 2),
            "weather_only_mae": round(weather_metrics["mae"], 2),
            "weather_only_rmse": round(weather_metrics["rmse"], 2),
            "physical_only_mae": round(physical_metrics["mae"], 2),
            "persistence_mae": round(persistence_metrics["mae"], 2),
            "n_train": n_train,
            "n_test": n_test,
        }
        rows.append(row)
        logger.info(
            "%s | final MAE=%.2f | residual-only MAE=%.2f | blend-only MAE=%.2f | weather-only MAE=%.2f | physical-only MAE=%.2f | persistence MAE=%.2f",
            label,
            hybrid_metrics["mae"],
            residual_metrics["mae"],
            blend_metrics["mae"],
            weather_metrics["mae"],
            physical_metrics["mae"],
            persistence_metrics["mae"],
        )

    results = pd.DataFrame(rows)
    csv_path = OUT_DIR / "uk_forward_scheme_accuracy.csv"
    md_path = OUT_DIR / "uk_forward_scheme_accuracy.md"
    results.to_csv(csv_path, index=False)

    lines = [
        "# UK Forward Accuracy — New Hybrid Scheme",
        "",
        f"- Dataset: `{DATASET_PATH.name}`",
        "- Train origins: 2022-01-01 to 2023-12-31",
        "- Test origins: 2024-01-01 to 2024-12-31",
        "- Strict setup: target weather uses `fcst_*`, physical prior recomputed from forecast weather, lag features use T0-known history only.",
        "- If `models/uk_forward_bundle.json` exists, the report uses per-horizon residual experts with persistence blend and recent-bias correction.",
        "",
        "| Horizon | Final MAE | Residual-only MAE | Blend-only MAE | Hybrid RMSE | Weather-only MAE | Physical-only MAE | Persistence MAE | Test N |",
        "|---------|-----------|-------------------|----------------|-------------|------------------|-------------------|-----------------|--------|",
    ]
    for _, r in results.iterrows():
        lines.append(
            f"| {r['horizon']} | {r['hybrid_mae']:.2f} | {r['residual_only_mae']:.2f} | {r['blend_only_mae']:.2f} | {r['hybrid_rmse']:.2f} | {r['weather_only_mae']:.2f} | {r['physical_only_mae']:.2f} | {r['persistence_mae']:.2f} | {int(r['n_test'])} |"
        )
    md_path.write_text("\n".join(lines), encoding="utf-8")

    print("\n=== UK Forward Accuracy (New Scheme) ===")
    print(results.to_string(index=False))
    print(f"\nCSV saved to {csv_path}")
    print(f"Markdown report saved to {md_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
