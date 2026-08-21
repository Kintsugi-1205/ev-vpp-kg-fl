from __future__ import annotations

import numpy as np
import pandas as pd

from carbon_trust.engine.carbon_corrector import HorizonModelBundle


def _train_frame() -> pd.DataFrame:
    n = 40
    idx = pd.RangeIndex(n)
    ci_now = pd.Series(np.linspace(100, 139, n), index=idx)
    phys_ci = pd.Series(np.linspace(110, 149, n), index=idx)
    residual_now = ci_now - phys_ci
    target_residual = 0.5 * residual_now + 3.0
    return pd.DataFrame({
        "phys_ci": phys_ci,
        "ci_now": ci_now,
        "residual_now": residual_now,
        "target_residual": target_residual,
        "target_direct": phys_ci + target_residual,
        "realized_error": np.linspace(-2.0, 2.0, n),
    })


def test_horizon_bundle_save_load_round_trip(tmp_path):
    df = _train_frame()
    bundle = HorizonModelBundle()
    bundle.fit_horizon("1h", df, ["phys_ci", "ci_now", "residual_now"], blend_weight=0.8, bias_window=3, error_delay_steps=2)
    path = tmp_path / "bundle.json"
    bundle.save(str(path))

    loaded = HorizonModelBundle()
    loaded.load(str(path))

    pred_a = bundle.predict_for_horizon("1h", df)
    pred_b = loaded.predict_for_horizon("1h", df)
    assert np.allclose(pred_a, pred_b)
    assert loaded.specs["1h"].blend_weight == 0.8
    assert loaded.specs["1h"].bias_window == 3


def test_horizon_bundle_applies_blend_and_bias_layers():
    df = _train_frame()
    bundle = HorizonModelBundle()
    bundle.fit_horizon("1h", df, ["phys_ci", "ci_now", "residual_now"], blend_weight=0.0, bias_window=2, error_delay_steps=2)

    parts = bundle.predict_components("1h", df, apply_blend=True, apply_bias_correction=True)
    assert np.allclose(parts["blend_pred"].to_numpy(float), df["ci_now"].to_numpy(float))
    assert np.isclose(parts["bias_adjustment"].iloc[0], 0.0)
    assert np.isclose(parts["bias_adjustment"].iloc[2], df["realized_error"].iloc[0])
    assert np.isclose(parts["bias_adjustment"].iloc[3], df["realized_error"].iloc[:2].mean())
