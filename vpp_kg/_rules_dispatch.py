from __future__ import annotations

import numpy as np

from ._rules_engine import ConstraintProjector


def dispatch_from_forecast(load_forecast: np.ndarray, flexibility: np.ndarray, capacity: np.ndarray, projector: ConstraintProjector | None = None) -> dict[str, object]:
    projector = projector or ConstraintProjector()
    load = np.asarray(load_forecast, dtype=np.float32)
    flex = np.asarray(flexibility, dtype=np.float32)
    if flex.shape[-1] >= 2:
        requested = load - flex[..., 0] + flex[..., 1]
    else:
        requested = load
    result = projector.project(requested, capacity)
    result.update({"objective": float(np.square(np.asarray(result["projected_power"]) - load).mean()), "dispatch_schema": "kgv4-dispatch-1.0"})
    return result
