from __future__ import annotations

import numpy as np


def evaluate_forecast(prediction: np.ndarray, target: np.ndarray) -> dict[str, float]:
    prediction = np.asarray(prediction, dtype=np.float32)
    target = np.asarray(target, dtype=np.float32)
    error = prediction - target
    mae = float(np.abs(error).mean())
    rmse = float(np.sqrt(np.square(error).mean()))
    denominator = float(np.square(target - target.mean()).sum())
    r2 = float(1.0 - np.square(error).sum() / denominator) if denominator > 0 else 0.0
    wape_denominator = float(np.abs(target).sum())
    wape = float(np.abs(error).sum() / max(wape_denominator, 1e-8))
    smape = float((2.0 * np.abs(error) / np.maximum(np.abs(prediction) + np.abs(target), 1e-6)).mean())
    return {"mae": mae, "rmse": rmse, "r2": r2, "wape": wape, "smape": smape}


def evaluate_vfl(centralized: dict[str, float], federated: dict[str, float]) -> dict[str, float | bool]:
    result: dict[str, float | bool] = {}
    for name in ("mae", "rmse", "mrr"):
        if name in centralized and name in federated:
            baseline = max(abs(float(centralized[name])), 1e-8)
            result[f"{name}_relative_gap"] = abs(float(federated[name]) - float(centralized[name])) / baseline
    gaps = [float(value) for key, value in result.items() if key.endswith("relative_gap")]
    result["within_five_percent"] = bool(gaps) and max(gaps) <= 0.05
    return result
