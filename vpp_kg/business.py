from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import numpy as np


def flexibility_summary(flexibility: np.ndarray) -> dict[str, float]:
    value = np.asarray(flexibility, dtype=np.float32)
    return {"up_reserve_mean": float(value[..., 0].mean()), "down_reserve_mean": float(value[..., 1].mean()), "total_reserve": float(value.sum())}


def carbon_accounting(power: np.ndarray, carbon_factor: np.ndarray | float = 0.5) -> dict[str, float]:
    energy = np.asarray(power, dtype=np.float32)
    factor = np.asarray(carbon_factor, dtype=np.float32)
    emissions = energy * factor
    return {"energy_kwh_proxy": float(energy.sum()), "carbon_factor_mean": float(factor.mean()), "emissions_kg_proxy": float(emissions.sum())}


def value_share(contribution: dict[str, float], total_value: float = 1.0) -> dict[str, float]:
    positive = {key: max(0.0, float(value)) for key, value in contribution.items()}
    denominator = sum(positive.values()) or 1.0
    return {key: total_value * value / denominator for key, value in positive.items()}


def build_business_report(*, graph: dict[str, Any], prediction: dict[str, Any], dispatch: dict[str, Any], federation: dict[str, Any] | None = None, output: str | Path | None = None) -> dict[str, Any]:
    projected = np.asarray(dispatch.get("projected_power", []), dtype=np.float32)
    flex = np.asarray(prediction.get("flexibility", np.zeros((*projected.shape, 2), dtype=np.float32)), dtype=np.float32)
    report = {
        "schema_version": "kgv4-business-report-1.0",
        "graph": graph,
        "prediction": {"keys": sorted(prediction.keys())},
        "flexibility": flexibility_summary(flex) if flex.size else {},
        "carbon": carbon_accounting(projected),
        "value_share": value_share({"charging": float(projected.sum()), "grid": float(np.abs(projected).sum()), "carbon": float(flex.sum()) if flex.size else 0.0}),
        "dispatch": {key: value for key, value in dispatch.items() if key not in {"raw_power", "projected_power"}},
        "federation": federation or {},
    }
    report["report_hash"] = hashlib.sha256(json.dumps(report, sort_keys=True, default=str).encode()).hexdigest()
    if output:
        path = Path(output)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return report


def generate_business_report(**kwargs: Any) -> dict[str, Any]:
    return build_business_report(**kwargs)
