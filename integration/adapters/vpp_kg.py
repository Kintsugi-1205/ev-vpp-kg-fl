from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

import numpy as np

from ..contracts import CandidateInput


def _load_constraint_projector():
    """Load the existing rules module without importing vpp_kg's Torch model.

    ``vpp_kg.__init__`` eagerly imports the neural model and therefore requires
    PyTorch even when a caller only needs the NumPy rule projector.  The fusion
    layer keeps the source systems untouched and loads the two required modules
    under a private package name instead.
    """
    source_root = Path(__file__).resolve().parents[2] / "vpp_kg"
    package_name = "_offline_fusion_vpp_kg"
    if package_name not in sys.modules:
        package = types.ModuleType(package_name)
        package.__path__ = [str(source_root)]
        package.__package__ = package_name
        sys.modules[package_name] = package

    for module_name, filename in (
        (f"{package_name}.config", "config.py"),
        (f"{package_name}._rules_engine", "_rules_engine.py"),
    ):
        if module_name in sys.modules:
            continue
        spec = importlib.util.spec_from_file_location(module_name, source_root / filename)
        if spec is None or spec.loader is None:
            raise ImportError(f"cannot load {source_root / filename}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        spec.loader.exec_module(module)
    return sys.modules[f"{package_name}._rules_engine"].ConstraintProjector


class VppKgAdapter:
    """Use the existing KGv4 rule projector as the grid-safety boundary."""

    def __init__(self) -> None:
        projector_type = _load_constraint_projector()
        self._projector = projector_type()

    def project(self, candidate: CandidateInput) -> dict[str, object]:
        available = candidate.available_grid_power_kw
        result = self._projector.project(
            np.asarray([candidate.requested_power_kw], dtype=np.float32),
            np.asarray([available], dtype=np.float32),
        )
        projected = float(result["projected_power"][0])
        ratio = projected / candidate.requested_power_kw
        return {
            "candidate_id": candidate.candidate_id,
            "station_id": candidate.station_id,
            "forecast_load_kw": candidate.forecast_load_kw,
            "grid_capacity_kw": candidate.grid_capacity_kw,
            "available_grid_power_kw": available,
            "requested_power_kw": candidate.requested_power_kw,
            "projected_power_kw": projected,
            "power_ratio": ratio,
            "original_feasible": candidate.requested_power_kw <= available,
            "was_projected": bool(result["repair_l1"] > 0),
            "rule_version": result["rule_version"],
            "rule_card_count": result["card_count"],
            "violations_after_projection": result["violations"],
            "valid_after_projection": result["valid"],
        }
