"""One-off label generation for the GridCharge EV emission-prediction model.

Runs the existing, already-validated LCA accounting engine
(`UKLCAEngine.process_gridcharge_sessions`) over the full GridCharge session
set to produce per-session ground-truth emissions (`carbon_gen_kg` /
`carbon_con_kg` / `carbon_mef_kg`). `episode_id` in the windowed output is the
row index into `GridChargeEVLoadSource.load_raw_sessions()`'s DataFrame, so
`CP ID` / `Connector` (dropped during per-episode aggregation) are joined back
from that raw session table.

Output is cached to CSV so training scripts don't need to re-run the LCA
engine on every experiment.

Note: `UKLCAEngine()` is constructed with a deliberately nonexistent
`model_path` here. This is a workaround for a pre-existing, unrelated bug in
`UKCarbonSignalProvider._load_model()` (also reproducible via the untouched
`scripts/run_uk_lca.py`): the persisted `models/uk_carbon_corrector.json`
expects `phys_wind_gen`/`phys_solar_gen`/`phys_renewable_pct` features that
`feature_builder.build_features()` no longer emits, so
`HybridCarbonModel.predict_corrected_ci()` raises `KeyError` during engine
construction. Pointing `model_path` at a missing file makes `_load_model()`
take its documented "hybrid model not found, using NESO actual only"
fallback (`self._hybrid_model = None`), which skips the broken call entirely
and falls back to actual historical UK carbon intensity — without modifying
`uk_carbon_signal.py` itself. See generated label CSV `ci_source`-equivalent
notes in the accompanying report for this tradeoff.
"""

from __future__ import annotations

import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from carbon_trust.engine.gridcharge_emission_model import WEATHER_COLUMNS, attach_weather_features
from carbon_trust.engine.uk_lca_windowed import UKLCAEngine
from infrastructure.data_sources.gridcharge_load import GridChargeEVLoadSource

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SESSIONS_CSV = os.path.join(REPO_ROOT, "data", "gridcharge", "samples", "december-2022.csv")
OUTPUT_CSV = os.path.join(REPO_ROOT, "data", "gridcharge", "emission_labels_december_2022.csv")


def main() -> int:
    if not os.path.exists(SESSIONS_CSV):
        logger.error("Sessions CSV not found: %s", SESSIONS_CSV)
        return 1

    # Workaround for pre-existing hybrid-corrector bug (see module docstring):
    # a nonexistent model_path makes _load_model() skip the broken
    # predict_corrected_ci() call and fall back to NESO actual CI.
    engine = UKLCAEngine(model_path="models/__missing_uk_carbon_corrector.json")
    logger.info("Running windowed LCA over all sessions in %s (no max_episodes cap)...", SESSIONS_CSV)
    labels = engine.process_gridcharge_sessions(csv_path=SESSIONS_CSV, max_episodes=None, method="windowed")
    if labels.empty:
        logger.error("No episodes produced by process_gridcharge_sessions")
        return 1
    logger.info("Generated %d episode labels", len(labels))

    source = GridChargeEVLoadSource()
    raw_sessions = source.load_raw_sessions(SESSIONS_CSV)
    cp_lookup = raw_sessions[["CP ID", "Connector"]].rename(columns={"CP ID": "cp_id", "Connector": "connector"})

    labels = labels.merge(cp_lookup, left_on="episode_id", right_index=True, how="left")

    logger.info("Attaching weather features from UK unified dataset...")
    labels = attach_weather_features(labels)

    keep_cols = [
        "episode_id", "session_start", "session_duration_hours", "session_energy_kwh",
        "cp_id", "connector",
        *WEATHER_COLUMNS,
        "carbon_gen_kg", "carbon_con_kg", "carbon_mef_kg",
        # Engine's own per-session average carbon intensity (g/kWh) —
        # total_carbon_*_kg * 1000 / total_energy_kwh, computed directly by
        # calculate_episode_lca_windowed(). Predicting this instead of the
        # absolute carbon_*_kg targets avoids asking the model to learn the
        # energy*intensity product implicitly: intensity is a narrower-range
        # quantity (see GridChargeEmissionModel.intensity_to_kg()), and
        # session_energy_kwh is already a known feature at inference time.
        "intensity_gen_g_kwh", "intensity_con_g_kwh", "intensity_mef_g_kwh",
        # Engine's own Monte Carlo 95% interval on carbon_gen/con_kg — kept as
        # a diagnostic reference only (not a model input/target), so the
        # engine's built-in uncertainty estimate can be compared against the
        # model's own quantile-regression interval (see
        # GridChargeEmissionModel.fit_quantiles/predict_interval).
        "mc_gen_low", "mc_gen_high", "mc_con_low", "mc_con_high",
        "total_grid_demand_kwh", "green_ratio",
    ]
    labels = labels[[c for c in keep_cols if c in labels.columns]]

    labels.to_csv(OUTPUT_CSV, index=False)
    logger.info("Saved %d labeled sessions to %s", len(labels), OUTPUT_CSV)
    print(f"\n=== GridCharge emission labels ({len(labels)} sessions) ===")
    print(labels[[
        "carbon_gen_kg", "carbon_con_kg", "carbon_mef_kg",
        "intensity_gen_g_kwh", "intensity_con_g_kwh", "intensity_mef_g_kwh",
    ]].describe())
    print(f"\nSaved to {OUTPUT_CSV}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
