"""Train and evaluate the GridCharge session-feature emission model.

Predicts a session's carbon emissions (gen/con/mef perspectives) purely from
session-level features (start time, duration, energy, CP ID, connector) — no
carbon-intensity signal is used at inference time. Ground-truth labels come
from `data/gridcharge/emission_labels_december_2022.csv`, generated once by
`scripts/generate_gridcharge_emission_labels.py` via the existing, validated
`UKLCAEngine.process_gridcharge_sessions()` LCA accounting pipeline.

Evaluation compares the LightGBM model against a Ridge linear baseline,
mirroring the residual-vs-baseline reporting convention used throughout this
project's forward-forecast evaluation (`scripts/train_uk_forward_models.py`).

Also trains and reports a second parameterization: predicting the engine's
own per-session carbon *intensity* (g/kWh, `INTENSITY_TARGETS`) instead of
the absolute carbon_*_kg quantity, then deriving carbon_*_kg by multiplying
the predicted intensity by the (known-at-inference) session_energy_kwh
feature (`intensity_to_kg()`). carbon_*_kg = session_energy_kwh *
intensity_*_g_kwh is a multiplicative target; fitting directly on intensity
avoids asking the model to implicitly learn that product. The
"intensity_comparison" section of the summary reports both the direct-kg fit
and this derived-kg-via-intensity fit side by side on the same test split so
the two parameterizations can be compared on equal footing.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys

import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from carbon_trust.engine.gridcharge_emission_model import (
    INTENSITY_TARGETS,
    KG_TARGET_FOR_INTENSITY,
    TARGETS,
    GridChargeEmissionModel,
    build_ridge_baseline_features,
    build_session_features,
    intensity_to_kg,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LABELS_CSV = os.path.join(REPO_ROOT, "data", "gridcharge", "emission_labels_december_2022.csv")
OUT_DIR = os.path.join(REPO_ROOT, "models", "gridcharge_emission")
SUMMARY_PATH = os.path.join(REPO_ROOT, "models", "gridcharge_emission_model_summary.json")
# Actual data only spans 2022-12-01..2022-12-25 (not the full month), so the
# held-out window is the last ~5 days of that observed range, not calendar
# end-of-month.
TEST_START = pd.Timestamp("2022-12-21", tz="UTC")
# Held-out slice of the *training* window used only to conformally calibrate
# the quantile-regression prediction interval (must be disjoint from the data
# fit_quantiles() trains on, or the calibration would underestimate the
# required adjustment). Not used by the point-estimate model.fit() call.
CALIB_START = pd.Timestamp("2022-12-17", tz="UTC")


def compute_metrics(actual: np.ndarray, pred: np.ndarray) -> dict:
    mask = np.isfinite(actual) & np.isfinite(pred)
    a, p = actual[mask], pred[mask]
    err = a - p
    mae = float(np.mean(np.abs(err)))
    rmse = float(np.sqrt(np.mean(err ** 2)))
    ss_res = float(np.sum(err ** 2))
    ss_tot = float(np.sum((a - np.mean(a)) ** 2))
    r2 = float(1 - ss_res / ss_tot) if ss_tot > 0 else float("nan")
    nonzero = a != 0
    mape = float(np.mean(np.abs(err[nonzero] / a[nonzero])) * 100) if nonzero.any() else float("nan")
    return {"mae": mae, "rmse": rmse, "r2": r2, "mape": mape, "n": int(len(a))}


def compute_interval_metrics(actual: np.ndarray, low: np.ndarray, high: np.ndarray) -> dict:
    """Empirical coverage + mean width of a (low, high) prediction interval.
    A well-calibrated P5-P95 interval should show coverage near 0.90.
    """
    mask = np.isfinite(actual) & np.isfinite(low) & np.isfinite(high)
    a, lo, hi = actual[mask], low[mask], high[mask]
    coverage = float(np.mean((a >= lo) & (a <= hi)))
    mean_width = float(np.mean(hi - lo))
    return {"coverage": coverage, "mean_width": mean_width, "n": int(len(a))}


def main() -> int:
    if not os.path.exists(LABELS_CSV):
        logger.info("Labels not found, generating via generate_gridcharge_emission_labels.py...")
        subprocess.run(
            [sys.executable, os.path.join(REPO_ROOT, "scripts", "generate_gridcharge_emission_labels.py")],
            check=True,
        )

    labels = pd.read_csv(LABELS_CSV, parse_dates=["session_start"])
    labels["session_start"] = pd.to_datetime(labels["session_start"], utc=True)
    logger.info("Loaded %d labeled sessions", len(labels))

    features = build_session_features(labels)
    train_mask = labels["session_start"] < TEST_START
    test_mask = labels["session_start"] >= TEST_START
    quantile_fit_mask = train_mask & (labels["session_start"] < CALIB_START)
    calib_mask = train_mask & (labels["session_start"] >= CALIB_START)
    logger.info("Train: %d sessions | Test: %d sessions", train_mask.sum(), test_mask.sum())
    logger.info(
        "Quantile-fit: %d sessions | Calibration: %d sessions (held out from quantile-fit)",
        quantile_fit_mask.sum(), calib_mask.sum(),
    )

    model = GridChargeEmissionModel()
    all_targets = TARGETS + INTENSITY_TARGETS
    model.fit(features.loc[train_mask], labels.loc[train_mask], targets=all_targets)
    logger.info("Fitting quantile-regression models (P5/P95) for prediction intervals...")
    model.fit_quantiles(features.loc[quantile_fit_mask], labels.loc[quantile_fit_mask], targets=all_targets)
    logger.info("Conformally calibrating prediction intervals on held-out calibration split...")
    model.calibrate_intervals(features.loc[calib_mask], labels.loc[calib_mask], targets=all_targets)

    ridge_train_X, cp_freq_map = build_ridge_baseline_features(features.loc[train_mask])
    ridge_test_X, _ = build_ridge_baseline_features(features.loc[test_mask], cp_freq_map=cp_freq_map)
    ridge_test_X = ridge_test_X.reindex(columns=ridge_train_X.columns, fill_value=0.0)

    rows = []
    for target in TARGETS:
        y_train = labels.loc[train_mask, target].to_numpy(float)
        y_test = labels.loc[test_mask, target].to_numpy(float)

        lgbm_pred = model.predict(features.loc[test_mask], target)
        lgbm_metrics = compute_metrics(y_test, lgbm_pred)

        low, high = model.predict_interval(features.loc[test_mask], target)
        interval_metrics = compute_interval_metrics(y_test, low, high)

        ridge = Ridge(alpha=1.0)
        ridge.fit(ridge_train_X, y_train)
        ridge_pred = ridge.predict(ridge_test_X)
        ridge_metrics = compute_metrics(y_test, ridge_pred)

        model.metrics[target] = {
            "lightgbm": lgbm_metrics,
            "ridge_baseline": ridge_metrics,
            "prediction_interval_p5_p95": interval_metrics,
        }
        rows.append({
            "target": target,
            "lgbm_mae": round(lgbm_metrics["mae"], 4),
            "lgbm_rmse": round(lgbm_metrics["rmse"], 4),
            "lgbm_r2": round(lgbm_metrics["r2"], 4),
            "lgbm_mape": round(lgbm_metrics["mape"], 2),
            "ridge_mae": round(ridge_metrics["mae"], 4),
            "ridge_rmse": round(ridge_metrics["rmse"], 4),
            "ridge_r2": round(ridge_metrics["r2"], 4),
            "interval_coverage": round(interval_metrics["coverage"], 4),
            "interval_mean_width": round(interval_metrics["mean_width"], 4),
            "n_train": int(train_mask.sum()),
            "n_test": int(test_mask.sum()),
        })
        logger.info(
            "%s | LightGBM MAE=%.4f RMSE=%.4f R2=%.4f | Ridge MAE=%.4f RMSE=%.4f R2=%.4f | "
            "P5-P95 coverage=%.4f mean_width=%.4f",
            target, lgbm_metrics["mae"], lgbm_metrics["rmse"], lgbm_metrics["r2"],
            ridge_metrics["mae"], ridge_metrics["rmse"], ridge_metrics["r2"],
            interval_metrics["coverage"], interval_metrics["mean_width"],
        )

    model.save(OUT_DIR)

    energy_test = labels.loc[test_mask, "session_energy_kwh"].to_numpy(float)
    intensity_rows = []
    for intensity_target in INTENSITY_TARGETS:
        kg_target = KG_TARGET_FOR_INTENSITY[intensity_target]
        y_train_intensity = labels.loc[train_mask, intensity_target].to_numpy(float)
        y_test_intensity = labels.loc[test_mask, intensity_target].to_numpy(float)
        y_test_kg = labels.loc[test_mask, kg_target].to_numpy(float)

        intensity_pred = model.predict(features.loc[test_mask], intensity_target)
        intensity_metrics = compute_metrics(y_test_intensity, intensity_pred)

        derived_kg_pred = intensity_to_kg(intensity_pred, energy_test)
        derived_kg_metrics = compute_metrics(y_test_kg, derived_kg_pred)

        low_i, high_i = model.predict_interval(features.loc[test_mask], intensity_target)
        low_kg, high_kg = intensity_to_kg(low_i, energy_test), intensity_to_kg(high_i, energy_test)
        derived_kg_interval_metrics = compute_interval_metrics(y_test_kg, low_kg, high_kg)

        ridge_intensity = Ridge(alpha=1.0)
        ridge_intensity.fit(ridge_train_X, y_train_intensity)
        ridge_intensity_pred = ridge_intensity.predict(ridge_test_X)
        ridge_intensity_metrics = compute_metrics(y_test_intensity, ridge_intensity_pred)

        direct_kg_r2 = next(r["lgbm_r2"] for r in rows if r["target"] == kg_target)

        model.metrics[intensity_target] = {
            "lightgbm_intensity": intensity_metrics,
            "ridge_intensity_baseline": ridge_intensity_metrics,
            "derived_kg_via_intensity": derived_kg_metrics,
            "derived_kg_interval_p5_p95": derived_kg_interval_metrics,
        }
        intensity_rows.append({
            "intensity_target": intensity_target,
            "kg_target": kg_target,
            "lgbm_intensity_r2": round(intensity_metrics["r2"], 4),
            "lgbm_intensity_mape": round(intensity_metrics["mape"], 2),
            "ridge_intensity_r2": round(ridge_intensity_metrics["r2"], 4),
            "derived_kg_r2": round(derived_kg_metrics["r2"], 4),
            "derived_kg_mae": round(derived_kg_metrics["mae"], 4),
            "direct_kg_r2": round(direct_kg_r2, 4),
            "derived_kg_interval_coverage": round(derived_kg_interval_metrics["coverage"], 4),
        })
        logger.info(
            "%s | intensity R2=%.4f (Ridge %.4f) | derived %s R2=%.4f vs direct-fit R2=%.4f | "
            "derived-interval coverage=%.4f",
            intensity_target, intensity_metrics["r2"], ridge_intensity_metrics["r2"],
            kg_target, derived_kg_metrics["r2"], direct_kg_r2,
            derived_kg_interval_metrics["coverage"],
        )

    summary = {
        "targets": rows,
        "intensity_comparison": intensity_rows,
        "caveats": {
            "carbon_mef_kg": (
                "Labels come from carbon_trust.engine.uk_mef.estimate_uk_mef(), a static "
                "ci_gen-threshold heuristic, not a dispatch/market-based marginal emission "
                "factor and with no short-run-vs-long-run marginal distinction. Treat "
                "predictions for this target as a simplified proxy, not a CLCA-grade "
                "marginal-emissions estimate."
            ),
            "interval_coverage": (
                "Empirical coverage of the P5-P95 LightGBM quantile-regression interval on "
                "the held-out test split, after split-conformal calibration (CQR) on a "
                "held-out calibration slice of the training window; a well-calibrated "
                "interval should show coverage near 0.90."
            ),
            "intensity_comparison": (
                "Compares fitting LightGBM directly on carbon_*_kg (direct_kg_r2) against "
                "fitting on the engine's own per-session intensity_*_g_kwh and deriving "
                "carbon_*_kg by multiplying the predicted intensity by the known "
                "session_energy_kwh feature (derived_kg_r2/derived_kg_mae). "
                "derived_kg_interval_coverage is the P5-P95 conformal interval fit on "
                "intensity and propagated through the same multiplication."
            ),
        },
    }
    with open(SUMMARY_PATH, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    print(pd.DataFrame(rows).to_string(index=False))
    print("\n=== Direct-kg fit vs derived-kg-via-intensity fit ===")
    print(pd.DataFrame(intensity_rows).to_string(index=False))
    print(f"\nModel saved to {OUT_DIR}")
    print(f"Summary saved to {SUMMARY_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
