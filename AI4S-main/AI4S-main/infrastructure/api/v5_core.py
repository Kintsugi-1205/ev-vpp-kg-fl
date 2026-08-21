"""V5 API shim — delegates to api.composition.run_lca_accounting.

The original api/v5_core.py was consolidated into api/composition.py.
This shim maintains backward compatibility for tests that import
run_lca_accounting_v5.
"""
from __future__ import annotations

import logging

from infrastructure.api.composition import run_lca_accounting

logger = logging.getLogger(__name__)


def run_lca_accounting_v5(
    accounting_date: str,
    power_data: dict,
    region: str = "cn-east-shanghai",
    mode: str = "batch",
    use_em_data: bool = True,
    em_historical_date: str | None = None,
    episode_stream=None,
    scenarios: list[str] | None = None,
    save_trust_artifacts: bool = True,
) -> dict:
    """Run LCA accounting (v5 API, delegates to composition root).

    Args:
        accounting_date: Date string "YYYY-MM-DD"
        power_data: Dict with Total_GWh, Coal_GWh, Wind_GWh, Solar_GWh
        region: Grid region identifier
        mode: "batch" or "realtime"
        use_em_data: Whether to use ElectricityMap data (forwarded to engine when supported)
        em_historical_date: Historical date for EM data (forwarded to engine when supported)
        episode_stream: Iterable of EpisodeData (required for mode="realtime")
        scenarios: List of scenario names (default: all 4)
        save_trust_artifacts: Whether to save manifest/receipt files

    Returns:
        Same result dict as api.composition.run_lca_accounting

    Raises:
        ValueError: If mode is invalid or realtime mode lacks episode_stream
    """
    if mode not in ("batch", "realtime"):
        raise ValueError(f"Invalid mode '{mode}'. Must be 'batch' or 'realtime'.")

    if mode == "realtime" and episode_stream is None:
        raise ValueError("episode_stream required for mode='realtime'")

    if use_em_data or em_historical_date:
        logger.info(
            "v5 shim: use_em_data=%s, em_historical_date=%s — "
            "these params are accepted but the composition root currently uses NASA weather. "
            "EM integration is available via data_sources.realtime_source for real-time mode.",
            use_em_data, em_historical_date,
        )

    return run_lca_accounting(
        accounting_date=accounting_date,
        power_data=power_data,
        grid_region=region,
        scenarios=scenarios,
        save_trust_artifacts=save_trust_artifacts,
    )
