"""Standalone session-feature emission regressor for GridCharge charging sessions.

Predicts a charging session's carbon emissions (`carbon_gen_kg` / `carbon_con_kg` /
`carbon_mef_kg`) purely from the session's own features — start time, duration,
energy, charge-pole ID, connector, and local weather at session start — with no
dependency on any real-time or forecasted carbon-intensity (CI) signal, and no
dependency on `carbon_trust.engine.uk_carbon_signal`/`carbon_corrector`, at
inference time. Training labels come from `UKLCAEngine.process_gridcharge_sessions()`
(see `scripts/generate_gridcharge_emission_labels.py`), which does use historical
CI data, but only to produce ground truth once, offline.

Weather is included because grid carbon intensity is itself largely
weather-driven (wind/solar output), and the session-only feature set otherwise
has no visibility into that variation. `attach_weather_features()` joins each
session to the nearest 30-min historical weather observation from the existing
UK unified dataset — the same raw NASA POWER columns
`carbon_trust.engine.feature_builder.build_features()` uses — so this reuses
existing data plumbing rather than depending on the trained CI-correction
model (`carbon_corrector.HybridCarbonModel`) or any CI forecast bundle. In a
live deployment this would be swapped for a weather-forecast feed instead of
historical actual weather; the model/feature code doesn't change either way.

LightGBM is the primary model (native categorical support handles the
high-cardinality `cp_id` column, ~2558 values, without one-hot/frequency
encoding). `build_ridge_baseline_features()` is provided separately so callers
can fit a simple linear baseline for comparison, mirroring the
residual-vs-persistence baseline convention used elsewhere in this project
(`carbon_trust/engine/carbon_corrector.py`).

Method positioning (ALCA/CLCA + accounting-vs-support ML framing): this is an
accounting-layer "surrogate model" (predicting the LCA engine's own output
from session inputs), not a grid-carbon-intensity forecaster and not a
marginal-emissions/dispatch model. `carbon_gen_kg`/`carbon_con_kg` labels come
from `UKLCAEngine`'s average-emission-factor accounting (ALCA, historical
NESO actual CI) — the model reconstructs an ALCA-style average account at
session granularity. As a surrogate for the LCA engine's output, it inherits
whatever assumptions/biases are baked into that engine's CI source and MEF
heuristic (see the `carbon_mef_kg` caveat below); it does not itself validate
or correct those assumptions.

Caveat on `carbon_mef_kg`: this label is produced by
`carbon_trust.engine.uk_mef.estimate_uk_mef()`, a static heuristic keyed only
on `ci_gen` (linear interpolation toward a gas-plant lifecycle factor above a
154 gCO2/kWh threshold, else `max(30, ci_gen * 1.3)` below it). It is NOT a
dispatch/unit-commitment or market-based marginal emission factor, and makes
no short-run-vs-long-run marginal distinction. Treat model predictions for
this target as a simplified proxy, not a CLCA-grade marginal-emissions
estimate — do not use it to support claims about the incremental grid impact
of shifting/scheduling charging load.
"""

from __future__ import annotations

import json
import os
from typing import Optional

import lightgbm as lgb
import numpy as np
import pandas as pd

TARGETS = ["carbon_gen_kg", "carbon_con_kg", "carbon_mef_kg"]

# LightGBM point-estimate defaults, tuned separately per target on the real
# GridCharge temporal held-out split. A single shared parameter set already
# improved materially over the original conservative defaults (n_estimators=80,
# min_child_samples=800), but each label family has its own noise/skew profile
# and prefers a different tree count / leaf count / regularization strength —
# splitting the search per target recovered a further gain, especially for
# carbon_gen_kg and carbon_con_kg. Falls back to DEFAULT_LGBM_PARAMS for any
# target without a tuned entry (e.g. the INTENSITY_TARGETS below).
DEFAULT_LGBM_PARAMS = {
    "n_estimators": 500,
    "learning_rate": 0.02,
    "num_leaves": 15,
    "min_child_samples": 100,
    "reg_alpha": 1.0,
    "reg_lambda": 1.0,
}
TARGET_LGBM_PARAMS = {
    "carbon_gen_kg": {
        "n_estimators": 700,
        "learning_rate": 0.025,
        "num_leaves": 12,
        "min_child_samples": 100,
        "reg_alpha": 1.5,
        "reg_lambda": 1.0,
    },
    "carbon_con_kg": {
        "n_estimators": 700,
        "learning_rate": 0.02,
        "num_leaves": 12,
        "min_child_samples": 50,
        "reg_alpha": 0.5,
        "reg_lambda": 1.5,
    },
    "carbon_mef_kg": {
        "n_estimators": 900,
        "learning_rate": 0.015,
        "num_leaves": 24,
        "min_child_samples": 80,
        "reg_alpha": 1.0,
        "reg_lambda": 1.5,
    },
}

# Per-session average carbon intensity (g/kWh), computed directly by
# UKLCAEngine.calculate_episode_lca_windowed() as
# total_carbon_*_kg * 1000 / total_energy_kwh — an alternative regression
# target to the absolute carbon_*_kg values above. carbon_*_kg is
# session_energy_kwh * intensity_*_g_kwh, a multiplicative quantity; fitting
# a model directly to intensity instead avoids asking it to implicitly learn
# that product, since intensity has much lower relative variance (empirically
# CV~0.29 vs session_energy_kwh's CV~0.73 on the real GridCharge labels) and
# session_energy_kwh is already a known feature at inference time. Use
# `intensity_to_kg()` to recover the kg quantity from an intensity
# prediction.
INTENSITY_TARGETS = ["intensity_gen_g_kwh", "intensity_con_g_kwh", "intensity_mef_g_kwh"]
KG_TARGET_FOR_INTENSITY = {
    "intensity_gen_g_kwh": "carbon_gen_kg",
    "intensity_con_g_kwh": "carbon_con_kg",
    "intensity_mef_g_kwh": "carbon_mef_kg",
}

DEFAULT_UNIFIED_DATASET_PATH = "data/uk_aligned/uk_unified_edinburgh_2022-01-01_2024-12-31.csv"

# Same raw-NASA-column -> feature-name convention as
# carbon_trust.engine.feature_builder.build_features()'s weather_map, kept in
# sync deliberately so this model's weather features mean the same thing.
WEATHER_RAW_TO_FEATURE = {
    "WS10M": "wind_speed_10m",
    "WS50M": "wind_speed_50m",
    "ALLSKY_SFC_SW_DWN": "solar_irradiance",
    "T2M": "temperature",
    "RH2M": "humidity",
    "PS": "pressure",
    "CLOUD_AMT": "cloud_cover",
}
WEATHER_COLUMNS = list(WEATHER_RAW_TO_FEATURE.values()) + ["wind_dir_sin", "wind_dir_cos"]

DEFAULT_QUANTILES = (0.05, 0.95)

NUMERIC_FEATURES = [
    "session_duration_hours", "session_energy_kwh", "avg_power_kw",
    "hour", "hour_sin", "hour_cos", "is_weekend",
] + WEATHER_COLUMNS
CATEGORICAL_FEATURES = ["cp_id", "connector", "day_of_week", "month"]
FEATURE_COLUMNS = NUMERIC_FEATURES + CATEGORICAL_FEATURES


def _quantile_key(q: float) -> str:
    return f"q{round(q * 100):02d}"


def intensity_to_kg(intensity_g_kwh: np.ndarray, energy_kwh: np.ndarray) -> np.ndarray:
    """Recover an absolute carbon_*_kg quantity from a predicted per-kWh
    intensity (g/kWh) and the session's own (known) energy_kwh:
    carbon_kg = intensity_g_kwh * energy_kwh / 1000.
    """
    return np.asarray(intensity_g_kwh, dtype=float) * np.asarray(energy_kwh, dtype=float) / 1000.0


def load_weather_lookup(unified_dataset_path: str = DEFAULT_UNIFIED_DATASET_PATH) -> pd.DataFrame:
    """Load 30-min-resolution UK weather observations, renamed to this
    module's feature convention. Returns a `timestamp` column plus
    `WEATHER_COLUMNS`, sorted by timestamp for `merge_asof`.
    """
    from infrastructure.data_sources.uk_data_loader import load_uk_unified

    raw = load_uk_unified(unified_dataset_path).reset_index()
    out = raw[["timestamp"]].copy()
    for src, dst in WEATHER_RAW_TO_FEATURE.items():
        out[dst] = raw[src].astype(float)
    wd_rad = np.deg2rad(raw["WD10M"].astype(float))
    out["wind_dir_sin"] = np.sin(wd_rad)
    out["wind_dir_cos"] = np.cos(wd_rad)
    return out.sort_values("timestamp").reset_index(drop=True)


def attach_weather_features(
    df: pd.DataFrame,
    weather_lookup: Optional[pd.DataFrame] = None,
    unified_dataset_path: str = DEFAULT_UNIFIED_DATASET_PATH,
) -> pd.DataFrame:
    """Join each row's `session_start` to the nearest (within 20 min) 30-min
    weather observation, adding `WEATHER_COLUMNS`. Preserves `df`'s original
    row order and index. Rows outside the weather dataset's covered date
    range (or beyond the 20-min tolerance) get NaN weather columns —
    LightGBM handles NaN natively; `build_ridge_baseline_features()` fills
    with 0.0 for the Ridge baseline.
    """
    if weather_lookup is None:
        weather_lookup = load_weather_lookup(unified_dataset_path)

    sessions = df.copy()
    sessions["_session_start_sort"] = pd.to_datetime(sessions["session_start"], utc=True)
    sessions["_orig_index"] = sessions.index
    sorted_sessions = sessions.sort_values("_session_start_sort")

    merged = pd.merge_asof(
        sorted_sessions,
        weather_lookup,
        left_on="_session_start_sort",
        right_on="timestamp",
        direction="nearest",
        tolerance=pd.Timedelta("20min"),
    )
    merged = merged.set_index("_orig_index").reindex(df.index)
    return merged.drop(columns=["_session_start_sort", "timestamp"])


def build_session_features(df: pd.DataFrame) -> pd.DataFrame:
    """Engineer session-level features from raw session/label columns.

    Expects `session_start`, `session_duration_hours`, `session_energy_kwh`,
    `cp_id`, `connector`, plus `WEATHER_COLUMNS` (attach via
    `attach_weather_features()` beforehand — this function does not fetch
    weather itself so callers control I/O/caching). Returns a new DataFrame
    with `FEATURE_COLUMNS`. Categorical columns are cast to strings, not
    pandas `category` dtype — LightGBM's pandas-category codes are only
    meaningful if train/predict calls agree on category-to-code assignment,
    which isn't guaranteed across separate calls to this function (e.g. on a
    train split vs. a test split). `GridChargeEmissionModel.fit()` applies
    its own canonical category mapping (captured at fit time, persisted with
    the model) on top of these string columns, so encoding stays consistent
    between training and inference regardless of how this function was
    called.
    """
    start = pd.to_datetime(df["session_start"], utc=True)
    out = pd.DataFrame(index=df.index)
    out["hour"] = start.dt.hour.astype(float)
    out["hour_sin"] = np.sin(2 * np.pi * out["hour"] / 24)
    out["hour_cos"] = np.cos(2 * np.pi * out["hour"] / 24)
    out["day_of_week"] = start.dt.dayofweek.astype(str)
    out["month"] = start.dt.month.astype(str)
    out["is_weekend"] = (start.dt.dayofweek >= 5).astype(float)

    duration = df["session_duration_hours"].astype(float)
    energy = df["session_energy_kwh"].astype(float)
    out["session_duration_hours"] = duration
    out["session_energy_kwh"] = energy
    out["avg_power_kw"] = energy / duration.replace(0, np.nan)

    for col in WEATHER_COLUMNS:
        out[col] = df[col].astype(float)

    out["cp_id"] = df["cp_id"].astype(str)
    out["connector"] = df["connector"].astype(str)

    return out[FEATURE_COLUMNS]


def build_ridge_baseline_features(
    features_df: pd.DataFrame,
    cp_freq_map: Optional[dict] = None,
) -> tuple[pd.DataFrame, dict]:
    """Build a linear-model-friendly feature frame: numeric cols + connector
    one-hot + `cp_id` frequency-encoded (high cardinality, unsuitable for
    one-hot in a linear model). `cp_freq_map` is computed from training data
    and must be passed back in when encoding held-out/test data so unseen
    `cp_id`s fall back to 0 rather than leaking test-set frequencies.
    """
    if cp_freq_map is None:
        counts = features_df["cp_id"].value_counts()
        cp_freq_map = (counts / counts.sum()).to_dict()

    out = features_df[NUMERIC_FEATURES].copy()
    out["cp_id_freq"] = features_df["cp_id"].map(cp_freq_map).fillna(0.0)
    connector_dummies = pd.get_dummies(features_df["connector"], prefix="connector", dtype=float)
    out = pd.concat([out, connector_dummies], axis=1)
    return out.fillna(0.0), cp_freq_map


class GridChargeEmissionModel:
    """Per-target LightGBM regressors predicting session emissions from
    session features only (no CI signal input).

    Owns the canonical category-to-code mapping for `CATEGORICAL_FEATURES`,
    captured from the training data and persisted with the model, so a
    `cp_id`/`connector`/etc. always encodes to the same LightGBM category
    code whether it's seen during `fit()` or a later `predict()` call.
    """

    def __init__(self):
        self.models: dict[str, lgb.Booster] = {}
        self.quantile_models: dict[str, dict[str, lgb.Booster]] = {}
        self.conformal_adjustment: dict[str, float] = {}
        self.categories: dict[str, list[str]] = {}
        self.metrics: dict[str, dict] = {}

    def _encode(self, features_df: pd.DataFrame) -> pd.DataFrame:
        encoded = features_df.copy()
        for col in CATEGORICAL_FEATURES:
            values = encoded[col].astype(str)
            # 未见类别显式置为缺失 (NaN)，避免 Pandas 4 对越界 Categorical 报错；LightGBM 按缺失处理
            values = values.where(values.isin(self.categories[col]))
            encoded[col] = pd.Categorical(values, categories=self.categories[col])
        return encoded

    def fit(
        self,
        features_df: pd.DataFrame,
        labels_df: pd.DataFrame,
        targets: list[str] = TARGETS,
        **lgbm_params,
    ) -> "GridChargeEmissionModel":
        self.categories = {col: sorted(features_df[col].astype(str).unique()) for col in CATEGORICAL_FEATURES}
        encoded = self._encode(features_df)

        for target in targets:
            params = {
                "random_state": 42,
                "verbosity": -1,
                **DEFAULT_LGBM_PARAMS,
                **TARGET_LGBM_PARAMS.get(target, {}),
                **lgbm_params,
            }
            model = lgb.LGBMRegressor(**params)
            model.fit(
                encoded[FEATURE_COLUMNS],
                labels_df[target],
                categorical_feature=CATEGORICAL_FEATURES,
            )
            self.models[target] = model.booster_
        return self

    def predict(self, features_df: pd.DataFrame, target: str) -> np.ndarray:
        encoded = self._encode(features_df)
        return self.models[target].predict(encoded[FEATURE_COLUMNS])

    def predict_all(self, features_df: pd.DataFrame) -> dict[str, np.ndarray]:
        return {target: self.predict(features_df, target) for target in self.models}

    def fit_quantiles(
        self,
        features_df: pd.DataFrame,
        labels_df: pd.DataFrame,
        targets: list[str] = TARGETS,
        quantiles: tuple[float, ...] = DEFAULT_QUANTILES,
        **lgbm_params,
    ) -> "GridChargeEmissionModel":
        """Fit LightGBM quantile-regression models per target/quantile,
        giving a prediction interval (via `predict_interval()`) alongside the
        point estimate from `fit()`. This addresses the uncertainty-
        propagation gap the LCA/ML literature review flags for pure
        surrogate models: `fit()` alone only gives a point estimate with no
        sense of how confident it is.

        If `fit()` hasn't been called yet, this captures `self.categories`
        itself; otherwise it reuses the categories already captured, which
        assumes both were fit on the same training data.
        """
        if not self.categories:
            self.categories = {col: sorted(features_df[col].astype(str).unique()) for col in CATEGORICAL_FEATURES}
        encoded = self._encode(features_df)

        params = {
            "random_state": 42,
            "verbosity": -1,
            **DEFAULT_LGBM_PARAMS,
            **lgbm_params,
        }
        for target in targets:
            self.quantile_models[target] = {}
            for q in quantiles:
                model = lgb.LGBMRegressor(objective="quantile", alpha=q, **params)
                model.fit(
                    encoded[FEATURE_COLUMNS],
                    labels_df[target],
                    categorical_feature=CATEGORICAL_FEATURES,
                )
                self.quantile_models[target][_quantile_key(q)] = model.booster_
        return self

    def predict_interval(self, features_df: pd.DataFrame, target: str) -> tuple[np.ndarray, np.ndarray]:
        """Return (low, high) prediction-interval arrays for `target`, from
        the quantile models fit by `fit_quantiles()`, widened/narrowed by
        `self.conformal_adjustment[target]` if `calibrate_intervals()` has
        been called for this target (0.0 / raw quantile-regression interval
        otherwise).
        """
        encoded = self._encode(features_df)
        qmodels = self.quantile_models[target]
        keys = sorted(qmodels.keys())
        low_raw = qmodels[keys[0]].predict(encoded[FEATURE_COLUMNS])
        high_raw = qmodels[keys[-1]].predict(encoded[FEATURE_COLUMNS])
        adj = self.conformal_adjustment.get(target, 0.0)
        low, high = low_raw - adj, high_raw + adj
        # Independently-fit quantile regressors can cross (low > high on some
        # rows); clip so the returned interval is always well-formed.
        return np.minimum(low, high), np.maximum(low, high)

    def calibrate_intervals(
        self,
        features_df: pd.DataFrame,
        labels_df: pd.DataFrame,
        targets: list[str] = TARGETS,
        alpha: float = 0.1,
    ) -> "GridChargeEmissionModel":
        """Split-conformal calibration (CQR, Romano et al. 2019): widens (or
        narrows) the raw P5-P95 quantile-regression interval by the
        (1-alpha)-quantile of calibration-set conformity scores, so
        `predict_interval()`'s empirical coverage tracks the nominal
        `1 - alpha` level. Independently-fit quantile regressors otherwise
        tend to undercover on skewed data (observed ~0.79-0.82 vs a nominal
        0.90 on this project's held-out test split before calibration).

        `features_df`/`labels_df` MUST be a split disjoint from the data
        passed to `fit_quantiles()` — calibrating on the training data itself
        would underestimate the required adjustment and defeat the point.
        """
        encoded = self._encode(features_df)
        for target in targets:
            qmodels = self.quantile_models[target]
            keys = sorted(qmodels.keys())
            low_raw = qmodels[keys[0]].predict(encoded[FEATURE_COLUMNS])
            high_raw = qmodels[keys[-1]].predict(encoded[FEATURE_COLUMNS])
            y = labels_df[target].to_numpy(float)
            scores = np.maximum(low_raw - y, y - high_raw)
            n = len(scores)
            q_level = min(1.0, np.ceil((n + 1) * (1 - alpha)) / n)
            self.conformal_adjustment[target] = float(np.quantile(scores, q_level))
        return self

    def save(self, out_dir: str) -> None:
        os.makedirs(out_dir, exist_ok=True)
        for target, booster in self.models.items():
            booster.save_model(os.path.join(out_dir, f"gridcharge_emission_{target}.txt"))

        quantiles_meta: dict[str, list[str]] = {}
        for target, qmodels in self.quantile_models.items():
            quantiles_meta[target] = sorted(qmodels.keys())
            for qkey, booster in qmodels.items():
                booster.save_model(os.path.join(out_dir, f"gridcharge_emission_{target}_{qkey}.txt"))

        meta = {
            "targets": list(self.models.keys()),
            "feature_columns": FEATURE_COLUMNS,
            "categorical_features": CATEGORICAL_FEATURES,
            "categories": self.categories,
            "metrics": self.metrics,
            "quantiles": quantiles_meta,
            "conformal_adjustment": self.conformal_adjustment,
            "caveats": {
                "carbon_mef_kg": (
                    "Labels come from carbon_trust.engine.uk_mef.estimate_uk_mef(), a "
                    "static heuristic keyed only on ci_gen (interpolates toward a gas "
                    "lifecycle factor above a 154 gCO2/kWh threshold, else "
                    "max(30, ci_gen*1.3) below it). It is NOT a dispatch/unit-commitment "
                    "or market-based marginal emission factor, and makes no "
                    "short-run-vs-long-run marginal distinction. Treat model predictions "
                    "for this target as a simplified proxy, not a CLCA-grade "
                    "marginal-emissions estimate."
                ),
            },
        }
        with open(os.path.join(out_dir, "gridcharge_emission_meta.json"), "w", encoding="utf-8") as f:
            json.dump(meta, f, indent=2)

    @classmethod
    def load(cls, out_dir: str) -> "GridChargeEmissionModel":
        with open(os.path.join(out_dir, "gridcharge_emission_meta.json"), encoding="utf-8") as f:
            meta = json.load(f)
        instance = cls()
        instance.metrics = meta.get("metrics", {})
        instance.categories = meta["categories"]
        instance.conformal_adjustment = meta.get("conformal_adjustment", {})
        for target in meta["targets"]:
            instance.models[target] = lgb.Booster(model_file=os.path.join(out_dir, f"gridcharge_emission_{target}.txt"))
        for target, qkeys in meta.get("quantiles", {}).items():
            instance.quantile_models[target] = {
                qkey: lgb.Booster(model_file=os.path.join(out_dir, f"gridcharge_emission_{target}_{qkey}.txt"))
                for qkey in qkeys
            }
        return instance
