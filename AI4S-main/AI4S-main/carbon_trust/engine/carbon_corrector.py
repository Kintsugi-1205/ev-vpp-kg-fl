"""Statistical Correction Model for Hybrid Carbon Intensity Estimation.

Implements the correction layer that learns systematic biases from the physical model.

Since scikit-learn/xgboost may not be available, this module provides:
  1. GradientBoostingCorrector: numpy-based gradient boosted trees (when sklearn available)
  2. LinearCorrector: regularized linear regression fallback (numpy only)

Both models predict the residual: actual_CI - physical_CI
Corrected CI = physical_CI + predicted_residual

The hybrid approach:
  - Physical model provides weather-dependent prior (interpretable)
  - Statistical model corrects for grid operational factors not captured by weather
  - Together they achieve significantly better accuracy than either alone
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

FEATURE_COLUMNS = [
    "wind_speed_10m", "wind_speed_50m", "solar_irradiance", "temperature",
    "humidity", "pressure", "cloud_cover",
    "wind_dir_sin", "wind_dir_cos",
    "hour_sin", "hour_cos", "dow_sin", "dow_cos", "month_sin", "month_cos",
    "is_winter", "is_spring", "is_summer", "is_autumn",
    "phys_wind_gen", "phys_solar_gen", "phys_ci", "phys_renewable_pct",
    "ci_lag1", "ci_lag2", "ci_rolling_6",
]


def get_available_features(feat_df: pd.DataFrame) -> list[str]:
    """Return feature columns that exist in the DataFrame."""
    return [c for c in FEATURE_COLUMNS if c in feat_df.columns]


@dataclass
class HorizonSpec:
    horizon: str
    feature_names: list[str]
    alpha: float = 1.0
    blend_weight: float = 1.0
    bias_window: int = 0
    error_delay_steps: int = 1
    train_metrics: dict[str, Any] = field(default_factory=dict)
    test_metrics: dict[str, Any] = field(default_factory=dict)


class HorizonModelBundle:
    """Per-horizon residual models with optional blend and bias correction."""

    def __init__(self):
        self.models: dict[str, LinearCorrector] = {}
        self.specs: dict[str, HorizonSpec] = {}
        self.metadata: dict[str, Any] = {}

    def fit_horizon(
        self,
        horizon: str,
        train_df: pd.DataFrame,
        feature_names: list[str],
        *,
        alpha: float = 1.0,
        blend_weight: float = 1.0,
        bias_window: int = 0,
        error_delay_steps: int = 1,
        train_metrics: Optional[dict[str, Any]] = None,
        test_metrics: Optional[dict[str, Any]] = None,
    ) -> HorizonSpec:
        cols_needed = feature_names + ["target_residual"]
        df_clean = train_df.dropna(subset=cols_needed)
        model = LinearCorrector(alpha=alpha)
        model.fit(df_clean[feature_names].values, df_clean["target_residual"].values, feature_names)
        spec = HorizonSpec(
            horizon=horizon,
            feature_names=list(feature_names),
            alpha=alpha,
            blend_weight=float(blend_weight),
            bias_window=int(bias_window),
            error_delay_steps=int(error_delay_steps),
            train_metrics=train_metrics or {},
            test_metrics=test_metrics or {},
        )
        self.models[horizon] = model
        self.specs[horizon] = spec
        return spec

    def predict_components(
        self,
        horizon: str,
        df_features: pd.DataFrame,
        *,
        apply_blend: bool = True,
        apply_bias_correction: bool = True,
    ) -> pd.DataFrame:
        if horizon not in self.models or horizon not in self.specs:
            raise KeyError(f"Unknown horizon: {horizon}")

        model = self.models[horizon]
        spec = self.specs[horizon]
        X = df_features.reindex(columns=spec.feature_names).values
        residual_pred = model.predict(X)

        if "phys_ci" in df_features.columns:
            hybrid = df_features["phys_ci"].to_numpy(float) + residual_pred
        else:
            hybrid = residual_pred.astype(float)
        hybrid = np.clip(hybrid, 0, 1000)

        persistence = None
        if "ci_now" in df_features.columns:
            persistence = df_features["ci_now"].to_numpy(float)
        elif "target_direct" in df_features.columns:
            persistence = df_features["target_direct"].to_numpy(float)

        blended = hybrid.copy()
        if apply_blend and persistence is not None:
            w = float(np.clip(spec.blend_weight, 0.0, 1.0))
            blended = np.clip(w * hybrid + (1.0 - w) * persistence, 0, 1000)

        bias_adjustment = np.zeros(len(df_features), dtype=float)
        if apply_bias_correction and spec.bias_window > 0 and "realized_error" in df_features.columns:
            bias_adjustment = _recent_bias_adjustment(
                df_features["realized_error"],
                spec.bias_window,
                spec.error_delay_steps,
            )
        corrected = np.clip(blended + bias_adjustment, 0, 1000)

        return pd.DataFrame({
            "hybrid_pred": hybrid,
            "blend_pred": blended,
            "bias_adjustment": bias_adjustment,
            "final_pred": corrected,
            "residual_pred": residual_pred,
            "persistence_pred": persistence if persistence is not None else np.full(len(df_features), np.nan),
        }, index=df_features.index)

    def predict_for_horizon(
        self,
        horizon: str,
        df_features: pd.DataFrame,
        *,
        apply_blend: bool = True,
        apply_bias_correction: bool = True,
    ) -> np.ndarray:
        parts = self.predict_components(
            horizon,
            df_features,
            apply_blend=apply_blend,
            apply_bias_correction=apply_bias_correction,
        )
        return parts["final_pred"].to_numpy(float)

    def save(self, path: str) -> None:
        payload = {
            "metadata": self.metadata,
            "horizons": {},
        }
        for horizon, spec in self.specs.items():
            model = self.models[horizon]
            payload["horizons"][horizon] = {
                "alpha": model.alpha,
                "weights": model.weights.tolist() if model.weights is not None else [],
                "bias": float(model.bias),
                "feature_names": spec.feature_names,
                "mean": model.mean_.tolist() if model.mean_ is not None else [],
                "std": model.std_.tolist() if model.std_ is not None else [],
                "y_mean": float(model.y_mean_),
                "y_std": float(model.y_std_),
                "blend_weight": float(spec.blend_weight),
                "bias_window": int(spec.bias_window),
                "error_delay_steps": int(spec.error_delay_steps),
                "train_metrics": spec.train_metrics,
                "test_metrics": spec.test_metrics,
            }
        with open(path, "w") as f:
            json.dump(payload, f, indent=2)
        logger.info("HorizonModelBundle saved to %s (%d horizons)", path, len(self.specs))

    def load(self, path: str) -> None:
        with open(path) as f:
            payload = json.load(f)
        self.metadata = payload.get("metadata", {})
        self.models = {}
        self.specs = {}
        for horizon, params in payload.get("horizons", {}).items():
            model = LinearCorrector(alpha=params.get("alpha", 1.0))
            model.weights = np.array(params.get("weights", []), dtype=float)
            model.bias = float(params.get("bias", 0.0))
            model.feature_names = list(params.get("feature_names", []))
            model.mean_ = np.array(params.get("mean", []), dtype=float)
            model.std_ = np.array(params.get("std", []), dtype=float)
            model.y_mean_ = float(params.get("y_mean", 0.0))
            model.y_std_ = float(params.get("y_std", 1.0))
            spec = HorizonSpec(
                horizon=horizon,
                feature_names=list(params.get("feature_names", [])),
                alpha=float(params.get("alpha", 1.0)),
                blend_weight=float(params.get("blend_weight", 1.0)),
                bias_window=int(params.get("bias_window", 0)),
                error_delay_steps=int(params.get("error_delay_steps", 1)),
                train_metrics=params.get("train_metrics", {}),
                test_metrics=params.get("test_metrics", {}),
            )
            self.models[horizon] = model
            self.specs[horizon] = spec
        logger.info("HorizonModelBundle loaded from %s (%d horizons)", path, len(self.specs))


def _recent_bias_adjustment(realized_error: pd.Series | np.ndarray, window: int, delay_steps: int = 1) -> np.ndarray:
    series = pd.Series(realized_error, copy=False).astype(float)
    return series.shift(max(int(delay_steps), 1)).rolling(window, min_periods=1).mean().fillna(0.0).to_numpy(float)


class LinearCorrector:
    """Ridge regression corrector using only numpy.

    Fits: residual = X @ w + b
    With L2 regularization: minimize ||y - Xw - b||^2 + alpha * ||w||^2

    This serves as both a baseline and a fallback when sklearn/xgboost
    are not available. Despite its simplicity, it captures the main
    systematic biases in the physical model.
    """

    def __init__(self, alpha: float = 1.0):
        self.alpha = alpha
        self.weights: Optional[np.ndarray] = None
        self.bias: float = 0.0
        self.feature_names: list[str] = []
        self.mean_: Optional[np.ndarray] = None
        self.std_: Optional[np.ndarray] = None
        self.y_mean_: float = 0.0
        self.y_std_: float = 1.0

    def fit(self, X: np.ndarray, y: np.ndarray, feature_names: list[str]) -> None:
        """Fit ridge regression with feature standardization.

        Args:
            X: Feature matrix (n_samples, n_features)
            y: Target residual values (n_samples,)
            feature_names: Names of features
        """
        n, d = X.shape
        self.feature_names = feature_names

        # Standardize features
        self.mean_ = np.nanmean(X, axis=0)
        self.std_ = np.nanstd(X, axis=0)
        self.std_[self.std_ < 1e-10] = 1.0

        X_norm = (X - self.mean_) / self.std_

        # Standardize target
        self.y_mean_ = np.nanmean(y)
        self.y_std_ = np.nanstd(y)
        if self.y_std_ < 1e-10:
            self.y_std_ = 1.0
        y_norm = (y - self.y_mean_) / self.y_std_

        # Replace NaN with 0 (after standardization)
        X_norm = np.nan_to_num(X_norm, nan=0.0)
        y_norm = np.nan_to_num(y_norm, nan=0.0)

        # Ridge regression: w = (X^T X + αI)^{-1} X^T y
        XtX = X_norm.T @ X_norm
        reg = self.alpha * np.eye(d)
        self.weights = np.linalg.solve(XtX + reg, X_norm.T @ y_norm)
        self.bias = 0.0  # Bias absorbed by standardization

        # Training metrics
        y_pred_norm = X_norm @ self.weights + self.bias
        residuals = y_norm - y_pred_norm
        rmse = np.sqrt(np.mean(residuals ** 2))
        r2 = 1 - np.var(residuals) / max(np.var(y_norm), 1e-10)

        logger.info("LinearCorrector fit: RMSE=%.3f (normalized), R²=%.3f, %d features", rmse, r2, d)

    def predict(self, X: np.ndarray) -> np.ndarray:
        """Predict residual values."""
        if self.weights is None:
            raise RuntimeError("Model not fitted")
        X_norm = (X - self.mean_) / self.std_
        X_norm = np.nan_to_num(X_norm, nan=0.0)
        y_norm = X_norm @ self.weights + self.bias
        return y_norm * self.y_std_ + self.y_mean_

    def save(self, path: str) -> None:
        """Save model parameters to JSON."""
        params = {
            "alpha": self.alpha,
            "weights": self.weights.tolist() if self.weights is not None else [],
            "bias": float(self.bias),
            "feature_names": self.feature_names,
            "mean": self.mean_.tolist() if self.mean_ is not None else [],
            "std": self.std_.tolist() if self.std_ is not None else [],
            "y_mean": float(self.y_mean_),
            "y_std": float(self.y_std_),
        }
        with open(path, "w") as f:
            json.dump(params, f, indent=2)
        logger.info("Model saved to %s", path)

    def load(self, path: str) -> None:
        """Load model parameters from JSON."""
        with open(path) as f:
            params = json.load(f)
        self.alpha = params["alpha"]
        self.weights = np.array(params["weights"])
        self.bias = params["bias"]
        self.feature_names = params["feature_names"]
        self.mean_ = np.array(params["mean"])
        self.std_ = np.array(params["std"])
        self.y_mean_ = params["y_mean"]
        self.y_std_ = params["y_std"]
        logger.info("Model loaded from %s (%d features)", path, len(self.feature_names))


class HybridCarbonModel:
    """Hybrid physical-statistical carbon intensity model.

    Combines:
      1. Physical model: weather → wind/solar → fuel mix → CI
      2. Statistical corrector: features → residual correction

    Corrected CI = Physical CI + Predicted Residual
    """

    def __init__(self, corrector: Optional[LinearCorrector] = None):
        self.corrector = corrector or LinearCorrector(alpha=1.0)
        self.feature_names: list[str] = []
        self.train_metrics: dict = {}
        self.test_metrics: dict = {}

    def train(
        self,
        df_features: pd.DataFrame,
        train_ratio: float = 0.8,
    ) -> dict:
        """Train the correction model with time-series split.

        Args:
            df_features: Feature matrix from feature_builder.build_features()
            train_ratio: Fraction of data for training (chronological split)

        Returns:
            Dictionary with train/test metrics
        """
        # Select available features
        avail_features = get_available_features(df_features)
        self.feature_names = avail_features

        # Drop rows with NaN in features or target
        cols_needed = avail_features + ["target_residual"]
        df_clean = df_features.dropna(subset=cols_needed)

        logger.info("Training data: %d samples, %d features", len(df_clean), len(avail_features))

        # Chronological split (NOT random — preserves time-series integrity)
        split_idx = int(len(df_clean) * train_ratio)
        df_train = df_clean.iloc[:split_idx]
        df_test = df_clean.iloc[split_idx:]

        X_train = df_train[avail_features].values
        y_train = df_train["target_residual"].values
        X_test = df_test[avail_features].values
        y_test = df_test["target_residual"].values

        logger.info("Train: %d samples (%s to %s), Test: %d samples (%s to %s)",
                    len(df_train), df_train.index[0], df_train.index[-1],
                    len(df_test), df_test.index[0], df_test.index[-1])

        # Fit corrector
        self.corrector.fit(X_train, y_train, avail_features)

        # Evaluate
        self.train_metrics = self._evaluate(X_train, y_train, df_train, "train")
        self.test_metrics = self._evaluate(X_test, y_test, df_test, "test")

        # Also evaluate baseline (physical-only)
        if "target_direct" in df_test.columns and "phys_ci" in df_test.columns:
            phys_only_mae = np.abs(df_test["target_direct"] - df_test["phys_ci"]).mean()
            self.test_metrics["physical_only_mae"] = phys_only_mae

        return {
            "train": self.train_metrics,
            "test": self.test_metrics,
            "n_features": len(avail_features),
            "feature_names": avail_features,
        }

    def _evaluate(
        self,
        X: np.ndarray,
        y_residual: np.ndarray,
        df: pd.DataFrame,
        split: str,
    ) -> dict:
        """Evaluate model performance."""
        y_pred_residual = self.corrector.predict(X)
        residual_error = y_residual - y_pred_residual

        mae_residual = np.abs(residual_error).mean()
        rmse_residual = np.sqrt(np.mean(residual_error ** 2))

        # Compute corrected CI
        if "target_direct" in df.columns and "phys_ci" in df.columns:
            ci_corrected = df["phys_ci"].values + y_pred_residual
            ci_actual = df["target_direct"].values
            ci_error = ci_actual - ci_corrected

            mae_ci = np.abs(ci_error).mean()
            rmse_ci = np.sqrt(np.mean(ci_error ** 2))

            # R²
            ss_res = np.sum(ci_error ** 2)
            ss_tot = np.sum((ci_actual - np.mean(ci_actual)) ** 2)
            r2 = 1 - ss_res / ss_tot if ss_tot > 0 else 0.0

            # Correlation
            corr = np.corrcoef(ci_actual, ci_corrected)[0, 1]

            # MBE (mean bias error)
            mbe = np.mean(ci_error)
        else:
            mae_ci = rmse_ci = r2 = corr = mbe = float("nan")

        metrics = {
            "mae_residual": round(float(mae_residual), 2),
            "rmse_residual": round(float(rmse_residual), 2),
            "mae_ci": round(float(mae_ci), 2),
            "rmse_ci": round(float(rmse_ci), 2),
            "r2": round(float(r2), 4),
            "correlation": round(float(corr), 4),
            "mbe": round(float(mbe), 2),
            "n_samples": len(df),
        }

        logger.info(
            "[%s] MAE=%.1f, RMSE=%.1f, R²=%.3f, Corr=%.3f, MBE=%.1f g/kWh",
            split, mae_ci, rmse_ci, r2, corr, mbe
        )

        return metrics

    def predict_corrected_ci(self, df_features: pd.DataFrame) -> np.ndarray:
        """Predict corrected carbon intensity for new data.

        Args:
            df_features: Feature matrix (must include phys_ci and feature columns)

        Returns:
            Corrected CI values (g/kWh)
        """
        X = df_features[self.feature_names].values
        X = np.nan_to_num(X, nan=0.0)
        residual_pred = self.corrector.predict(X)

        if "phys_ci" in df_features.columns:
            ci_corrected = df_features["phys_ci"].values + residual_pred
        else:
            ci_corrected = residual_pred  # Direct prediction fallback

        return np.clip(ci_corrected, 0, 1000)  # Physical bounds

    def save(self, path: str) -> None:
        """Save hybrid model."""
        self.corrector.save(path)
        # Also save metadata
        meta_path = path.replace(".json", "_meta.json")
        meta = {
            "feature_names": self.feature_names,
            "train_metrics": self.train_metrics,
            "test_metrics": self.test_metrics,
        }
        with open(meta_path, "w") as f:
            json.dump(meta, f, indent=2)

    def load(self, path: str) -> None:
        """Load hybrid model."""
        self.corrector.load(path)
        meta_path = path.replace(".json", "_meta.json")
        if os.path.exists(meta_path):
            with open(meta_path) as f:
                meta = json.load(f)
            self.feature_names = meta.get("feature_names", [])
            self.train_metrics = meta.get("train_metrics", {})
            self.test_metrics = meta.get("test_metrics", {})


def compare_models(df_features: pd.DataFrame) -> pd.DataFrame:
    """Compare Physical-only, Linear-only, and Hybrid models.

    Returns:
        DataFrame with comparison metrics
    """
    from engine.feature_builder import build_features

    results = []

    # Model 1: Physical-only
    if "target_direct" in df_features.columns and "phys_ci" in df_features.columns:
        valid = df_features[["target_direct", "phys_ci"]].dropna()
        error = valid["target_direct"] - valid["phys_ci"]
        results.append({
            "model": "Physical-only",
            "MAE": round(np.abs(error).mean(), 1),
            "RMSE": round(np.sqrt(np.mean(error ** 2)), 1),
            "R²": round(1 - np.var(error) / np.var(valid["target_direct"]), 3),
            "Correlation": round(np.corrcoef(valid["target_direct"], valid["phys_ci"])[0, 1], 3),
        })

    # Model 2: Linear-only (direct prediction)
    avail_features = get_available_features(df_features)
    if avail_features and "target_direct" in df_features.columns:
        cols = avail_features + ["target_direct"]
        df_clean = df_features.dropna(subset=cols)
        if len(df_clean) > 100:
            split = int(len(df_clean) * 0.8)
            X_train = df_clean.iloc[:split][avail_features].values
            y_train = df_clean.iloc[:split]["target_direct"].values
            X_test = df_clean.iloc[split:][avail_features].values
            y_test = df_clean.iloc[split:]["target_direct"].values

            direct_model = LinearCorrector(alpha=1.0)
            direct_model.fit(X_train, y_train, avail_features)
            y_pred = direct_model.predict(X_test)

            error = y_test - y_pred
            results.append({
                "model": "Linear-only (direct)",
                "MAE": round(np.abs(error).mean(), 1),
                "RMSE": round(np.sqrt(np.mean(error ** 2)), 1),
                "R²": round(max(0, 1 - np.var(error) / np.var(y_test)), 3),
                "Correlation": round(np.corrcoef(y_test, y_pred)[0, 1], 3),
            })

    # Model 3: Hybrid (physical + residual correction)
    hybrid = HybridCarbonModel(LinearCorrector(alpha=1.0))
    metrics = hybrid.train(df_features)
    if "test" in metrics:
        results.append({
            "model": "Hybrid (Physical + Linear)",
            "MAE": metrics["test"].get("mae_ci", float("nan")),
            "RMSE": metrics["test"].get("rmse_ci", float("nan")),
            "R²": metrics["test"].get("r2", float("nan")),
            "Correlation": metrics["test"].get("correlation", float("nan")),
        })

    return pd.DataFrame(results)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    import os
    from engine.uk_physical_models import run_physical_model
    from engine.feature_builder import build_features

    test_path = "data/uk_aligned/uk_unified_edinburgh_2024-01-01_2024-03-31.csv"

    if os.path.exists(test_path):
        df = pd.read_csv(test_path, parse_dates=["timestamp"])
        print(f"Loaded: {df.shape}")

        # Run physical model
        df = run_physical_model(df)

        # Build features
        feat = build_features(df)
        print(f"Features: {feat.shape}")

        # Compare models
        print("\n=== Model Comparison ===")
        comparison = compare_models(feat)
        print(comparison.to_string(index=False))

        # Train and save final hybrid model
        model = HybridCarbonModel(LinearCorrector(alpha=1.0))
        metrics = model.train(feat)

        model_path = "models/uk_carbon_corrector.json"
        os.makedirs("models", exist_ok=True)
        model.save(model_path)
        print(f"\nModel saved to {model_path}")

        # Feature importance (absolute weight)
        if model.corrector.weights is not None:
            importance = pd.DataFrame({
                "feature": model.feature_names,
                "weight": model.corrector.weights,
                "abs_weight": np.abs(model.corrector.weights),
            }).sort_values("abs_weight", ascending=False)
            print("\n=== Feature Importance (Top 10) ===")
            print(importance.head(10).to_string(index=False))
    else:
        print(f"Dataset not found: {test_path}")
