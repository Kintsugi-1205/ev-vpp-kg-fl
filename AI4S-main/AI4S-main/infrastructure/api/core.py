"""
VPP-EV LCA Public API (V4)
===========================
Programmatic interface for carbon accounting.

This module delegates to api.composition.run_lca_accounting (V7 decoupled API)
to avoid code duplication. It maintains the same function signature for
backward compatibility with existing code that imports from infrastructure.api.core.

Usage:
    from infrastructure.api.core import run_lca_accounting

    result = run_lca_accounting(
        accounting_date="2025-06-15",
        power_data={'Total_GWh': 80.9, 'Coal_GWh': 77.1, 'Wind_GWh': 2.9, 'Solar_GWh': 0.9},
        grid_region="cn-east-shanghai",
    )
"""

from __future__ import annotations

from typing import Optional

# M5 fix: delegate to composition root instead of duplicating ~140 lines.
# The composition root has all the input validation, trust artifact handling,
# and Protocol-based extensibility. This module is now a thin shim.
from infrastructure.api.composition import run_lca_accounting as _run_lca_accounting_v7


def run_lca_accounting(
    accounting_date: str,
    power_data: dict,
    grid_region: str = "cn-east-shanghai",
    scenarios: list[str] | None = None,
    save_trust_artifacts: bool = True,
    trust_dir: str = "trust/artifacts",
) -> dict:
    """Run the complete LCA carbon accounting pipeline (V4 API).

    Delegates to api.composition.run_lca_accounting (V7 decoupled API).
    Maintains the same function signature for backward compatibility.

    Args:
        accounting_date: Date string "YYYY-MM-DD"
        power_data: Dict with Total_GWh, Coal_GWh, Wind_GWh, Solar_GWh
        grid_region: Grid region identifier
        scenarios: List of scenario names to process (default: all 4)
        save_trust_artifacts: Whether to save manifest/receipt files
        trust_dir: Directory for trust artifacts

    Returns:
        dict with keys:
            'scenarios': dict of scenario_name -> DataFrame results
            'manifest': InputManifest object
            'receipt': CalculationReceipt object
            'assertions': list of SignedAssertion dicts
            'summary': dict with aggregate metrics
    """
    return _run_lca_accounting_v7(
        accounting_date=accounting_date,
        power_data=power_data,
        grid_region=grid_region,
        scenarios=scenarios,
        save_trust_artifacts=save_trust_artifacts,
        trust_dir=trust_dir,
    )
