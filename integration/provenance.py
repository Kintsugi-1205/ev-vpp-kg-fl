from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any


def _fingerprint(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"path": str(path), "available": False, "sha256_16": None}
    digest = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    return {"path": str(path), "available": True, "sha256_16": digest}


def build_provenance(project_root: Path, scenario_source: str, data_kind: str) -> dict[str, Any]:
    """Record precisely which existing modules participate in one fusion run."""
    ai4s = project_root / "AI4S-main" / "AI4S-main"
    return {
        "mode": "offline_research_prototype",
        "data": {
            "source": scenario_source,
            "kind": data_kind,
            "alignment": "candidate_id/station_id/ISO-8601 time/kW/kWh/gCO2-per-kWh",
            "forecast_source": "scenario_supplied_offline_forecast",
        },
        "modules": {
            "recommendation": {
                "name": "AI4S.ChargingOptimizer",
                **_fingerprint(ai4s / "ev_charging" / "recsys" / "optimizer.py"),
            },
            "grid_constraint": {
                "name": "vpp_kg.ConstraintProjector",
                **_fingerprint(project_root / "vpp_kg" / "_rules_engine.py"),
            },
            "carbon_accounting": {
                "name": "AI4S.account_from_telemetry",
                **_fingerprint(ai4s / "carbon_trust" / "engine" / "realtime_engine.py"),
            },
            "points": {
                "name": "AI4S.carbon_to_points",
                **_fingerprint(ai4s / "carbon_trust" / "credit" / "points" / "conversion.py"),
            },
            "trust": {
                "name": "AI4S.BlockLedger",
                **_fingerprint(ai4s / "carbon_trust" / "trust" / "ledger" / "block_ledger.py"),
            },
        },
        "boundaries": [
            "No active KGv4 prediction checkpoint is available; load forecasts are scenario inputs.",
            "The ledger is a local Merkle research ledger, not a production Fabric deployment.",
            "Scenario data must not be described as observations of one real user or station unless externally aligned.",
        ],
    }
