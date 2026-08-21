"""Engine layer return contracts — pure data, no IO, no concrete deps.

These dataclasses define the structured return types for the LCA engine.
They replace the CSV side-channel communication pattern (run_lca_with_dashboard
returns None + writes files) with explicit in-memory objects.

Usage:
    from engine.contracts import ScenarioResult, BatchLcaResult
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import pandas as pd


@dataclass(frozen=True)
class ScenarioResult:
    """Single-scenario LCA output.

    Replaces the LCA_Result_{name}.csv side channel. All fields are immutable
    after construction. The `report` DataFrame contains per-episode aggregated
    metrics (energy, carbon, intensity, grade, additionality, hash chain, etc.).
    """
    name: str                          # 'Office' / 'Residential' / 'Commercial' / 'Highway'
    report: pd.DataFrame               # per-episode report (was written to CSV)
    hash_chain: list[str]              # SHA-256 chain fingerprints
    total_energy_kwh: float            # sum of Episode_Energy_kWh
    total_carbon_kg: float             # sum of Con_Carbon_kg
    avg_intensity_g_kwh: float         # total_carbon_kg / total_energy_kwh * 1000
    credited_kg: float                 # sum of credited carbon savings
    grade_counts: dict[str, int] = field(default_factory=lambda: {'A': 0, 'B': 0, 'C': 0})
    additionality_passed: int = 0      # count of episodes passing additionality


@dataclass(frozen=True)
class BatchLcaResult:
    """Aggregate engine output returned to the composition root.

    Contains all scenario results keyed by name, plus optional sensitivity
    analysis (Morris) run on the first representative scenario.
    """
    scenarios: dict[str, ScenarioResult]   # keyed by scenario name
    accounting_date: str                    # ISO date "YYYY-MM-DD"
    sensitivity: Optional[pd.DataFrame] = None  # Morris result (first scenario)
