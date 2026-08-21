"""Tests for the GridCharge session-feature emission model.

Uses small synthetic session data (not the real 169k-session dataset) to keep
these tests fast and self-contained.
"""

from __future__ import annotations

import json
import os

import numpy as np
import pandas as pd

from carbon_trust.engine.gridcharge_emission_model import (
    CATEGORICAL_FEATURES,
    FEATURE_COLUMNS,
    INTENSITY_TARGETS,
    KG_TARGET_FOR_INTENSITY,
    NUMERIC_FEATURES,
    TARGETS,
    WEATHER_COLUMNS,
    GridChargeEmissionModel,
    attach_weather_features,
    build_ridge_baseline_features,
    build_session_features,
    intensity_to_kg,
)


def _synthetic_sessions(n: int = 200, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    starts = pd.date_range("2022-12-01", periods=n, freq="90min", tz="UTC")
    duration = rng.uniform(0.5, 4.0, n)
    energy = rng.uniform(2.0, 40.0, n)
    cp_id = rng.integers(0, 20, n).astype(str)
    connector = rng.integers(0, 3, n).astype(str)

    df = pd.DataFrame({
        "session_start": starts,
        "session_duration_hours": duration,
        "session_energy_kwh": energy,
        "cp_id": cp_id,
        "connector": connector,
    })
    for col in WEATHER_COLUMNS:
        df[col] = rng.uniform(0.0, 10.0, n)
    # Deterministic-ish target correlated with energy/duration so the model has signal to learn.
    df["carbon_gen_kg"] = 0.2 * energy + 0.05 * duration + rng.normal(0, 0.01, n)
    df["carbon_con_kg"] = 0.18 * energy + rng.normal(0, 0.01, n)
    df["carbon_mef_kg"] = 0.25 * energy + rng.normal(0, 0.01, n)
    # Consistent with the real engine's intensity_*_g_kwh = carbon_*_kg * 1000 / energy_kwh.
    df["intensity_gen_g_kwh"] = df["carbon_gen_kg"] / energy * 1000
    df["intensity_con_g_kwh"] = df["carbon_con_kg"] / energy * 1000
    df["intensity_mef_g_kwh"] = df["carbon_mef_kg"] / energy * 1000
    return df


def _synthetic_weather_lookup(start: str = "2022-12-01", periods: int = 2000) -> pd.DataFrame:
    rng = np.random.default_rng(1)
    timestamps = pd.date_range(start, periods=periods, freq="30min", tz="UTC")
    lookup = pd.DataFrame({"timestamp": timestamps})
    for col in WEATHER_COLUMNS:
        lookup[col] = rng.uniform(0.0, 10.0, periods)
    return lookup


def test_build_session_features_columns_and_dtypes():
    df = _synthetic_sessions(n=10)
    features = build_session_features(df)

    assert list(features.columns) == FEATURE_COLUMNS
    for col in NUMERIC_FEATURES:
        assert pd.api.types.is_float_dtype(features[col])
    for col in CATEGORICAL_FEATURES:
        # pandas <3 gives object dtype for .astype(str); pandas >=3 gives str dtype
        assert features[col].dtype == object or pd.api.types.is_string_dtype(features[col])

    assert (features["hour_sin"].between(-1.0, 1.0)).all()
    assert (features["hour_cos"].between(-1.0, 1.0)).all()

    expected_power = df["session_energy_kwh"] / df["session_duration_hours"]
    np.testing.assert_allclose(features["avg_power_kw"].to_numpy(), expected_power.to_numpy())


def test_build_session_features_zero_duration_yields_nan_power():
    df = _synthetic_sessions(n=3)
    df.loc[0, "session_duration_hours"] = 0.0
    features = build_session_features(df)
    assert np.isnan(features["avg_power_kw"].iloc[0])


def test_build_ridge_baseline_features_unseen_cp_id_maps_to_zero():
    df = _synthetic_sessions(n=50)
    features = build_session_features(df)
    train_X, cp_freq_map = build_ridge_baseline_features(features)
    assert "cp_id_freq" in train_X.columns
    assert any(c.startswith("connector_") for c in train_X.columns)

    unseen = features.iloc[[0]].copy()
    unseen["cp_id"] = "unseen-cp-id-not-in-training"
    test_X, _ = build_ridge_baseline_features(unseen, cp_freq_map=cp_freq_map)
    assert test_X["cp_id_freq"].iloc[0] == 0.0


def test_model_fit_predict_save_load_roundtrip(tmp_path):
    df = _synthetic_sessions(n=300)
    features = build_session_features(df)
    train_mask = np.arange(len(df)) < 250
    test_mask = ~train_mask

    model = GridChargeEmissionModel()
    model.fit(features.loc[train_mask], df.loc[train_mask], targets=TARGETS, n_estimators=20)

    preds_before = model.predict_all(features.loc[test_mask])
    for target in TARGETS:
        assert preds_before[target].shape == (test_mask.sum(),)
        assert np.isfinite(preds_before[target]).all()

    out_dir = str(tmp_path / "gridcharge_emission")
    model.save(out_dir)
    loaded = GridChargeEmissionModel.load(out_dir)

    preds_after = loaded.predict_all(features.loc[test_mask])
    for target in TARGETS:
        np.testing.assert_allclose(preds_before[target], preds_after[target], rtol=1e-6)


def test_model_predict_handles_unseen_categorical_value(tmp_path):
    df = _synthetic_sessions(n=100)
    features = build_session_features(df)

    model = GridChargeEmissionModel()
    model.fit(features, df, targets=["carbon_gen_kg"], n_estimators=10)

    unseen = features.iloc[[0]].copy()
    unseen["cp_id"] = "cp-id-never-seen-in-training"
    pred = model.predict(unseen, "carbon_gen_kg")
    assert pred.shape == (1,)
    assert np.isfinite(pred).all()


def test_model_fit_learns_better_than_constant_baseline():
    df = _synthetic_sessions(n=400)
    features = build_session_features(df)
    train_mask = np.arange(len(df)) < 320
    test_mask = ~train_mask

    # Production defaults (min_child_samples=800) are tuned for the ~140k-row
    # real dataset and can't split meaningfully on this 320-row synthetic
    # sample, so override with small-data-appropriate values here.
    model = GridChargeEmissionModel()
    model.fit(
        features.loc[train_mask], df.loc[train_mask], targets=["carbon_gen_kg"],
        n_estimators=50, num_leaves=15, min_child_samples=5,
    )

    pred = model.predict(features.loc[test_mask], "carbon_gen_kg")
    actual = df.loc[test_mask, "carbon_gen_kg"].to_numpy()
    model_mae = np.mean(np.abs(actual - pred))

    constant_pred = np.full_like(actual, df.loc[train_mask, "carbon_gen_kg"].mean())
    constant_mae = np.mean(np.abs(actual - constant_pred))

    assert model_mae < constant_mae


def test_attach_weather_features_nearest_match():
    df = pd.DataFrame({
        "session_start": pd.to_datetime([
            "2022-12-01 00:04:00", "2022-12-01 00:29:00",
        ], utc=True),
    })
    lookup = _synthetic_weather_lookup(periods=10)
    merged = attach_weather_features(df, weather_lookup=lookup)

    assert list(merged.index) == list(df.index)
    for col in WEATHER_COLUMNS:
        np.testing.assert_allclose(merged[col].iloc[0], lookup[col].iloc[0])
        np.testing.assert_allclose(merged[col].iloc[1], lookup[col].iloc[1])


def test_attach_weather_features_out_of_tolerance_yields_nan():
    df = pd.DataFrame({
        "session_start": pd.to_datetime(["2019-01-01 00:00:00"], utc=True),
    })
    lookup = _synthetic_weather_lookup(start="2022-12-01", periods=10)
    merged = attach_weather_features(df, weather_lookup=lookup)
    assert merged[WEATHER_COLUMNS].isna().all(axis=None)


def test_attach_weather_features_preserves_row_order_and_index():
    df = _synthetic_sessions(n=30).drop(columns=WEATHER_COLUMNS)
    shuffled = df.sample(frac=1.0, random_state=7)
    lookup = _synthetic_weather_lookup(periods=2000)
    merged = attach_weather_features(shuffled, weather_lookup=lookup)
    assert list(merged.index) == list(shuffled.index)
    pd.testing.assert_series_equal(merged["session_start"], shuffled["session_start"])


def test_fit_quantiles_predict_interval_shape_and_ordering():
    df = _synthetic_sessions(n=300)
    features = build_session_features(df)
    train_mask = np.arange(len(df)) < 250
    test_mask = ~train_mask

    model = GridChargeEmissionModel()
    model.fit(features.loc[train_mask], df.loc[train_mask], targets=["carbon_gen_kg"], n_estimators=20)
    model.fit_quantiles(
        features.loc[train_mask], df.loc[train_mask], targets=["carbon_gen_kg"],
        n_estimators=20, min_child_samples=5,
    )

    low, high = model.predict_interval(features.loc[test_mask], "carbon_gen_kg")
    assert low.shape == (test_mask.sum(),)
    assert high.shape == (test_mask.sum(),)
    assert np.isfinite(low).all() and np.isfinite(high).all()
    assert (low <= high).all()


def test_quantile_models_save_load_roundtrip(tmp_path):
    df = _synthetic_sessions(n=300)
    features = build_session_features(df)
    train_mask = np.arange(len(df)) < 250
    test_mask = ~train_mask

    model = GridChargeEmissionModel()
    model.fit(features.loc[train_mask], df.loc[train_mask], targets=["carbon_gen_kg"], n_estimators=20)
    model.fit_quantiles(
        features.loc[train_mask], df.loc[train_mask], targets=["carbon_gen_kg"],
        n_estimators=20, min_child_samples=5,
    )

    low_before, high_before = model.predict_interval(features.loc[test_mask], "carbon_gen_kg")

    out_dir = str(tmp_path / "gridcharge_emission_quantiles")
    model.save(out_dir)
    loaded = GridChargeEmissionModel.load(out_dir)

    low_after, high_after = loaded.predict_interval(features.loc[test_mask], "carbon_gen_kg")
    np.testing.assert_allclose(low_before, low_after, rtol=1e-6)
    np.testing.assert_allclose(high_before, high_after, rtol=1e-6)


def test_calibrate_intervals_sets_adjustment_and_matches_predict_interval():
    df = _synthetic_sessions(n=600, seed=5)
    features = build_session_features(df)
    fit_mask = np.arange(len(df)) < 400
    calib_mask = (np.arange(len(df)) >= 400) & (np.arange(len(df)) < 500)
    test_mask = np.arange(len(df)) >= 500

    model = GridChargeEmissionModel()
    model.fit_quantiles(
        features.loc[fit_mask], df.loc[fit_mask], targets=["carbon_gen_kg"],
        n_estimators=30, min_child_samples=5,
    )
    low_raw, high_raw = model.predict_interval(features.loc[test_mask], "carbon_gen_kg")

    model.calibrate_intervals(features.loc[calib_mask], df.loc[calib_mask], targets=["carbon_gen_kg"])
    assert "carbon_gen_kg" in model.conformal_adjustment
    assert np.isfinite(model.conformal_adjustment["carbon_gen_kg"])

    low_cal, high_cal = model.predict_interval(features.loc[test_mask], "carbon_gen_kg")
    adj = model.conformal_adjustment["carbon_gen_kg"]
    # predict_interval() applies the stored adjustment symmetrically to the
    # raw quantile bounds before the low<=high clip.
    np.testing.assert_allclose(np.minimum(low_raw - adj, high_raw + adj), low_cal, rtol=1e-6)
    np.testing.assert_allclose(np.maximum(low_raw - adj, high_raw + adj), high_cal, rtol=1e-6)


def test_calibrate_intervals_persists_through_save_load(tmp_path):
    df = _synthetic_sessions(n=600, seed=6)
    features = build_session_features(df)
    fit_mask = np.arange(len(df)) < 400
    calib_mask = (np.arange(len(df)) >= 400) & (np.arange(len(df)) < 500)
    test_mask = np.arange(len(df)) >= 500

    model = GridChargeEmissionModel()
    model.fit(features.loc[fit_mask], df.loc[fit_mask], targets=["carbon_gen_kg"], n_estimators=30, min_child_samples=5)
    model.fit_quantiles(
        features.loc[fit_mask], df.loc[fit_mask], targets=["carbon_gen_kg"],
        n_estimators=30, min_child_samples=5,
    )
    model.calibrate_intervals(features.loc[calib_mask], df.loc[calib_mask], targets=["carbon_gen_kg"])

    out_dir = str(tmp_path / "gridcharge_emission_conformal")
    model.save(out_dir)
    loaded = GridChargeEmissionModel.load(out_dir)

    assert loaded.conformal_adjustment == model.conformal_adjustment
    low_before, high_before = model.predict_interval(features.loc[test_mask], "carbon_gen_kg")
    low_after, high_after = loaded.predict_interval(features.loc[test_mask], "carbon_gen_kg")
    np.testing.assert_allclose(low_before, low_after, rtol=1e-6)
    np.testing.assert_allclose(high_before, high_after, rtol=1e-6)


def test_save_meta_includes_mef_caveat(tmp_path):
    df = _synthetic_sessions(n=100)
    features = build_session_features(df)

    model = GridChargeEmissionModel()
    model.fit(features, df, targets=["carbon_gen_kg"], n_estimators=10)

    out_dir = str(tmp_path / "gridcharge_emission_caveat")
    model.save(out_dir)

    with open(os.path.join(out_dir, "gridcharge_emission_meta.json"), encoding="utf-8") as f:
        meta = json.load(f)
    assert "carbon_mef_kg" in meta["caveats"]
    assert "marginal" in meta["caveats"]["carbon_mef_kg"].lower()


def test_intensity_to_kg_basic_multiplication():
    intensity = np.array([100.0, 200.0, 0.0])
    energy = np.array([10.0, 5.0, 3.0])
    kg = intensity_to_kg(intensity, energy)
    np.testing.assert_allclose(kg, [1.0, 1.0, 0.0])


def test_model_fit_predict_intensity_target_and_derive_kg():
    df = _synthetic_sessions(n=300)
    features = build_session_features(df)
    train_mask = np.arange(len(df)) < 250
    test_mask = ~train_mask

    model = GridChargeEmissionModel()
    model.fit(
        features.loc[train_mask], df.loc[train_mask],
        targets=INTENSITY_TARGETS, n_estimators=20, min_child_samples=5,
    )

    for intensity_target in INTENSITY_TARGETS:
        pred_intensity = model.predict(features.loc[test_mask], intensity_target)
        assert pred_intensity.shape == (test_mask.sum(),)
        assert np.isfinite(pred_intensity).all()

        energy_test = df.loc[test_mask, "session_energy_kwh"].to_numpy(float)
        derived_kg = intensity_to_kg(pred_intensity, energy_test)
        assert derived_kg.shape == (test_mask.sum(),)
        assert np.isfinite(derived_kg).all()

        kg_target = KG_TARGET_FOR_INTENSITY[intensity_target]
        actual_kg = df.loc[test_mask, kg_target].to_numpy(float)
        # Model should learn the (energy-independent) intensity signal well
        # enough that deriving kg via multiplication beats a naive constant.
        constant_pred = np.full_like(actual_kg, df.loc[train_mask, kg_target].mean())
        assert np.mean(np.abs(actual_kg - derived_kg)) < np.mean(np.abs(actual_kg - constant_pred))


def test_kg_and_intensity_targets_coexist_in_same_model(tmp_path):
    df = _synthetic_sessions(n=200)
    features = build_session_features(df)

    model = GridChargeEmissionModel()
    model.fit(features, df, targets=TARGETS + INTENSITY_TARGETS, n_estimators=15, min_child_samples=5)
    assert set(model.models.keys()) == set(TARGETS) | set(INTENSITY_TARGETS)

    out_dir = str(tmp_path / "gridcharge_emission_mixed_targets")
    model.save(out_dir)
    loaded = GridChargeEmissionModel.load(out_dir)
    assert set(loaded.models.keys()) == set(TARGETS) | set(INTENSITY_TARGETS)
