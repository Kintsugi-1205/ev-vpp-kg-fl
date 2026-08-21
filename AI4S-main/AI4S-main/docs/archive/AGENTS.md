# AGENTS.md

This file provides guidance to Codex (Codex.ai/code) when working with code in this repository.

## Project Overview

This is a **VPP-EV LCA (Virtual Power Plant - Electric Vehicle Life Cycle Assessment) carbon accounting system** v5.0 that calculates the carbon footprint of EV charging sessions across different usage scenarios, with **industrial-grade credibility** (data provenance, calculation verification, carbon credit standard alignment).

### Core Capabilities

- **Multi-source carbon intensity**: ElectricityMap API v3/v4 (priority) → MEE annual emission factors → NASA satellite modeling (fallback), with 5-minute resolution load profiles
- **ElectricityMap historical data**: Full historical archive from 2017-01-01 to present via `/v4/carbon-intensity/past-range` endpoint
- **SustainGym ACN-Data validation**: Real EV charging sessions from Caltech/JPL (501 sessions, Summer 2021) for LCA validation
- **Physics-based loss modeling**: dynamic grid transmission, temperature+SOC dependent battery (Arrhenius + LFP nonlinear), charger efficiency, BMS cooling
- **Wind/solar physical models**: height extrapolation (10m→100m), air density correction, PV temperature degradation (IEC 61853), dynamic curtailment correction
- **Triple-perspective carbon accounting**: AEF-generation, AEF-consumption, MEF (complete output)
- **Monte Carlo uncertainty quantification**: 1000 simulations per episode, 4-parameter joint perturbation, 95% confidence intervals
- **Grid-average + scenario ranking carbon credit grading** (v4.2): Episodes compared to scenario average — A (CI_high < avg), B (mean < avg), C (mean >= avg); ranking overlay (top 30%/mid 40%/bottom 30%) when all same grade
- **Dual-stage real-time grading** (v4.3): Preliminary grade uses 30-day historical sliding average; post-hoc correction upgrades to final using actual batch scenario average
- **Streaming real-time ranking** (v5.0): O(log N) complexity episode grading for real-time processing
- **Additionality assessment** (v4.3): barrier/performance/practice three-test framework with relative-ranking barrier test (any green behavior counts)
- **Anti-double-counting**: deterministic unique credit IDs with append-only JSONL registry
- **Data provenance**: InputManifest records every data source's origin, fetch time, SHA-256 hash
- **Calculation receipts**: CalculationReceipt with intermediate checkpoints for independent verification
- **Signed assertions**: HMAC-SHA256 signed claims replace the previous toy ZKP implementation
- **Verification script**: `python -m trust.verify` — anyone can re-verify results
- **Multi-source carbon flow tracing**: 6 power sources + manufacturing with source-specific lifecycle CEFs
- **Morris global sensitivity analysis**: R=10, standard trajectory design
- **24-hour carbon intensity forecasting** (v5.0): Short/medium/long-term three-stage prediction for VPP charging optimization

## Running the Code

```bash
# Run LCA analysis (for June power stats) — interactive mode (V4)
python lca_6.py

# Run LCA analysis (for December power stats) — interactive mode (V4)
python lca_12.py

# Programmatic API (V4)
from api.core import run_lca_accounting
result = run_lca_accounting(
    accounting_date="2025-06-15",
    power_data={'Total_GWh': 80.9, 'Coal_GWh': 77.1, 'Wind_GWh': 2.9, 'Solar_GWh': 0.9},
)

# V5.0: Real-time carbon accounting (5-min resolution)
from api.v5_core import run_lca_accounting_v5
result = run_lca_accounting_v5(
    accounting_date="2025-06-15",
    power_data={'Total_GWh': 80.9, 'Coal_GWh': 77.1, 'Wind_GWh': 2.9, 'Solar_GWh': 0.9},
    region="cn-east-shanghai",
    mode="batch",
    use_em_data=True,  # Use ElectricityMap real-time data
)

# V5.0: Use EM historical data for specific time period
result = run_lca_accounting_v5(
    accounting_date="2025-06-15",
    power_data={...},
    region="us-ca-caiso",
    mode="batch",
    em_historical_date="2021-06-15",  # Fetch 2021 historical data
)

# V5.0: SustainGym ACN-Data validation
python lca_sustaingym_validate.py

# Verify results independently
python -m trust.verify --receipt trust/artifacts/2025-06-15_receipt.json
```

The interactive scripts prompt for a date in `YYYY-MM-DD` format. They fetch NASA POWER API data for the entire month, then compute LCA metrics for the specified day.

## Architecture (v5.0 Modular)

```
AI4S/
├── config/
│   └── params.yaml              # All physical parameters + EM/SustainGym config
├── data_sources/
│   ├── realtime_source.py       # V5: Real-time carbon intensity (EM API v3/v4)
│   ├── sustaingym_load.py       # V5: SustainGym ACN-Data loader
│   ├── degradation_chain.py     # V5: 3-tier degradation chain manager
│   └── grid_carbon.py           # V4: Multi-source CEF (EM → MEE → NASA fallback)
├── engine/
│   ├── realtime_engine.py       # V5: Real-time LCA engine (5-min resolution)
│   ├── cef_curve.py             # V5: 5-min CEF curve generation
│   ├── monte_carlo.py           # V5: Vectorized Monte Carlo
│   └── physical_models.py       # V4/V5 shared physics models
├── forecast/
│   └── forecaster.py            # V5: 24h carbon intensity forecasting
├── trust/
│   ├── manifest.py              # InputManifest — data provenance tracking
│   ├── receipt.py               # CalculationReceipt — computation audit trail
│   ├── signed_assertion.py      # HMAC-SHA256 signed claims (replaces ZKP)
│   └── verify.py                # Standalone verification script
├── credit/
│   ├── streaming_ranker.py      # V5: Streaming real-time ranking (O(log N))
│   ├── grading.py               # Grid-average + ranking grading, dual-stage (v4.3)
│   ├── additionality.py         # Three-test additionality (relative-ranking barrier)
│   └── anti_double_count.py     # Unique credit IDs + append-only registry
├── api/
│   ├── v5_core.py               # V5: run_lca_accounting_v5() — unified entry point
│   └── core.py                  # V4: run_lca_accounting() — backward compatible
├── lca_12.py                    # V4: Main calculation script (December power data)
├── lca_6.py                     # V4: Main calculation script (June power data)
├── lca_validate.py              # V4: Visualization and validation script
├── lca_sustaingym_validate.py   # V5: SustainGym ACN-Data validation
├── lca_compare_caiso_sources.py # V5: CAISO source comparison (EM vs SustainGym)
├── data/                        # Input EV charging datasets
│   └── sustaingym/              # V5: SustainGym ACN-Data
│       └── evcharging/
│           ├── caltech/
│           │   └── Summer_2021.csv.gz  # 501 sessions (Summer 2021)
│           └── jpl/
├── tests/                       # 150+ tests (physical models, integration, v4/v5 modules)
└── docs/                        # Technical reports and literature reviews
```

### Core Data Flow

1. **Data Source Layer** (`data_sources/grid_carbon.py`)
   - **HybridSource**: tries electricityMap API first → MEE annual factors → NASA+K-Factor model
   - **MEEAnnualSource**: uses MEE published provincial grid emission factors (Shanghai: 793.4 g/kWh for 2025)
   - **NASAModelSource**: original weather-based CEF modeling (kept as fallback + cross-validation)
   - **Hourly load profile**: replaces flat monthly average with realistic 24h demand curve (peak at 14-17h, valley at 2-5h)
   - This fixes the v3 bug where Green_Ratio was flattened to ~5% range by the constant denominator

2. **Carbon Intensity Modeling** (`generate_dynamic_carbon_curve` in `lca_12.py`)
   - K-factor anchoring with **sanity checks** (warns if K outside 0.01-1000)
   - **Hourly-varying total generation** (not flat monthly average) — uses `compute_load_profile_hourly()`
   - Wind/solar physics: cubic power curve, height extrapolation, air density correction, PV temperature degradation
   - Curtailment correction: wind 4%, solar 2% (East China Grid 2024)
   - Residual load decomposition: coal(72%)/gas(16%)/nuclear(8%)/hydro(4%)
   - Three emission factor perspectives: AEF-gen (~708), AEF-con (~570), MEF (~815) g/kWh
   - Consumption-side CEF: physics-based displacement model
   - Carbon flow tracing: 6-source hourly fractions with source-specific lifecycle CEFs
   - Temporal smoothing: circular Gaussian (sigma=1.2h)

3. **LCA Calculation Engine** (`run_lca_with_dashboard` in `lca_12.py`)
   - Processes EV charging datasets across 4 scenarios: Office, Residential, Commercial, Highway
   - Temperature-dependent battery resistance (Arrhenius, Ea/k=1500)
   - SOC-dependent battery resistance (LFP nonlinear, +15% at extremes)
   - BMS thermal management (liquid cooling pump 0.5-2kW)
   - Dynamic grid loss: `base_loss * (0.4 + 0.6 * load_factor^2)`
   - Battery manufacturing amortization with recycling credit (net 47 kgCO2/kWh)
   - Monte Carlo uncertainty quantification (1000 sims, per-episode seed 42+episode_id)
   - **v4.2 grid-average + scenario ranking credit grading** (A/B/C by comparison to scenario average; ranking overlay when uniform)
   - **v4.3 dual-stage grading** (preliminary via historical sliding avg → final via post-hoc correction)
   - **Additionality assessment** (three-test: barrier with relative ranking, performance, practice)
   - **Anti-double-counting** (unique credit IDs + JSONL registry)
   - **Signed assertions** (replaces toy ZKP with HMAC-SHA256)
   - Hash chain fingerprint (SHA-256, deterministic with accounting_date)
   - Morris sensitivity analysis (5 params, R=10)

4. **Trust Layer** (`trust/`)
   - **InputManifest**: records every input data source with {source_name, fetch_url, fetch_time, data_hash}
   - **CalculationReceipt**: records {input_manifest_hash, config_hash, parameters_snapshot, intermediate_checkpoints, result_hash}
   - **Signed assertions**: HMAC-SHA256 over claim + evidence hash + timestamps, with expiration
   - **verify.py**: independently verifies receipt hash chain and manifest integrity

### Scenario Configuration

```python
SCENARIO_CONFIGS = {
    'Office':      {'grid_loss_base': 0.05, 'r_batt_ref': 0.045, 'r_batt_temp_ref': 25.0},
    'Residential': {'grid_loss_base': 0.06, 'r_batt_ref': 0.050, 'r_batt_temp_ref': 25.0},
    'Commercial':  {'grid_loss_base': 0.05, 'r_batt_ref': 0.040, 'r_batt_temp_ref': 25.0},
    'Highway':     {'grid_loss_base': 0.03, 'r_batt_ref': 0.035, 'r_batt_temp_ref': 25.0}
}
```

### Key Physical Models

- **Charger Efficiency**: Base efficiency (0.90-0.96) modulated by load rate
- **Battery Thermal Loss**: I^2R losses with Arrhenius temperature correction (0C: 1.58x baseline) + SOC nonlinear correction (+15% at extremes: `1 + 0.15*((soc-0.5)/0.45)^2`)
- **BMS Cooling**: Base 0.5kW + 0.15kW/°C above 30°C threshold
- **Dynamic Grid Loss**: `base_loss * (0.4 + 0.6 * load_factor^2)`, varies hourly
- **Hourly Load Profile**: `compute_load_profile_hourly()` — 24-point curve scaled to monthly total, peak/valley ratio ~1.6x
- **Amortized Manufacturing**: Net 62-15=47 kgCO2/kWh over 2000 cycles at 90% DoD
- **Coal Baseline**: 775 * 1.10 = 852.5 g/kWh (direct: ICCT 2025; upstream: UNECE 2021)

### Credit Grading (v4.1 Savings-Significance Based)

| Grade | Condition | Factor | Meaning |
|-------|-----------|--------|---------|
| A | saved_ci_low > 0 | 1.0 | Savings significant even at worst case — full credit |
| B | saved_kg > 0 but saved_ci_low <= 0 | 0.7 | Savings positive on average but uncertain — 30% buffer |
| C | saved_kg <= 0 | 0.3 | No meaningful savings — 70% buffer |

The grade reflects confidence that claimed carbon savings are real, not just statistical artifacts. `saved_ci_low` is the Monte Carlo 2.5th percentile of savings (kg CO2). This replaces the v4.0 CI-width approach (which gave all episodes B grade because coal CEF uncertainty dominated the CI-width ratio uniformly).

### Additionality Assessment

Three independent tests (score ≥ 2 out of 3 passes = additional):
1. **Barrier test**: Is green charging ≥ 5%? Or is it VPP-scheduled?
2. **Performance test**: Is carbon intensity < 90% of baseline (793.4 * 0.9 = 714 g/kWh)?
3. **Practice test**: Is intensity below scenario average?

### Monte Carlo Parameters

| Parameter | Distribution | Range |
|-----------|-------------|-------|
| Coal CEF | Normal(775, 40) | [700, 900] g/kWh |
| Manufacturing | LogNormal(62, 12) | [30, 120] kgCO2/kWh |
| Grid Loss | Triangular(2%, 5%, 8%) | - |
| Charger Efficiency | Uniform(-2%, +2%) | offset |

### Multi-Source Power Mix (Generation Side)

Residual load decomposition (2024 East China Grid):
- Coal: 72% x 775 g/kWh x 1.10 = 613.8
- Gas: 16% x 400 g/kWh x 1.15 = 73.6
- Nuclear: 8% x 12 g/kWh x 1.05 = 1.0
- Hydro: 4% x 20 g/kWh x 1.20 = 1.0
- Weighted CEF: ~689.4 g/kWh (with upstream)

### Carbon Flow Tracing (Source-Specific CEFs)

Each power source uses its independent lifecycle CEF:
- Coal: 852.5, Gas: 460.0, Nuclear: 12.6, Hydro: 24.0, Wind: 12.1, Solar: 44.0 g/kWh

### Dataset Structure

Input CSV files (`data/EV_Dataset_*.csv`) contain:
- `Episode_ID`: Charging session identifier
- `TimeOfDay_s`: Seconds since midnight
- `Power_kW`: Charging power
- `Current_A`: Current
- `Charger_Type_Code`: 1=Slow, 2=Fast, 3=Ultra-fast
- `Rated_Power_kW`: Charger rated capacity
- `SOC_percent`: State of charge percentage

Output files (`LCA_Result_*.csv`) contain:
- Per-episode aggregated metrics (energy, carbon, intensity, grid demand)
- Triple perspective: Gen/Consumption/MEF intensity
- Green electricity ratio, average temperature, average SOC, average grid loss
- Monte Carlo 95% confidence intervals (MC_Gen_Low/High, MC_Con_Low/High)
- **v4.1 savings-significance credit grading** (Credit_Grade, Credit_Factor, Credited_kg, CI_Width_Ratio, Savings_Significant)
- **v4 additionality** (Additionality, Additionality_Score)
- Carbon flow tracing (CF_Coal_kg through CF_Solar_kg, CF_Mfg_kg + percentages)
- SHA-256 hash chain fingerprint

Trust artifacts (in `trust/artifacts/`):
- `{date}_manifest.json` — InputManifest with all data source provenance
- `{date}_receipt.json` — CalculationReceipt with parameter snapshot and checkpoints
- `{date}_assertions.json` — Signed assertions for verified claims

Credit registry (in `trust/credit_registry/`):
- `credits.jsonl` — Append-only log of all registered credits (anti-double-counting)

## Script Differences

- `lca_6.py` and `lca_12.py` are identical except for `nbs_stats`
- `lca_6.py`: Uses June power mix data (Total: 80.9 GWh, Coal: 77.1 GWh)
- `lca_12.py`: Uses December power mix data (Total: 70.3 GWh, Coal: 67.0 GWh)

## Key Dependencies

- `pandas>=2.0.0`: Data manipulation and aggregation
- `numpy>=1.24.0`: Numerical computations for physics models
- `requests>=2.31.0`: NASA POWER API calls
- `hashlib` (stdlib): SHA-256 carbon fingerprinting and assertion signing
- `hmac` (stdlib): HMAC-SHA256 signed assertions
- `json` (stdlib): Serialization for manifests, receipts, and fingerprints
- `dataclasses` (stdlib): Structured data types (InputManifest, CalculationReceipt, etc.)
- `yaml` (optional, for config loading): `pip install pyyaml`

## Development Notes

- SSL warnings are intentionally disabled for NASA API calls
- Coal baseline for comparison is 852.5 g/kWh (775 direct + 10% upstream)
- NASA API timeout is set to 20 seconds
- Results are saved as CSV in the project root; trust artifacts in `trust/artifacts/`
- Monte Carlo uses per-episode independent seed (42+episode_id) for reproducibility
- Grid demand ratio for MC is calculated per-episode from actual physics model
- MC uses scenario-specific grid_loss_base from SCENARIO_CONFIGS
- Hash chain uses accounting_date + sequential index for reproducibility
- K-Factor has sanity checks: warns if outside 0.01-1000 range
- Green_Ratio uses hourly-varying load profile (not flat monthly average)
- Signed assertions use HMAC-SHA256 with configurable signing key (env: `LCA_SIGNING_KEY`)
- Credit registry is append-only JSONL — no deletion, no modification
- The old `zk_prove_green_ratio_threshold` function is still in lca_12.py but no longer called; replaced by `create_green_ratio_assertion` in trust/signed_assertion.py

## v3 → v4 Migration Summary

| Aspect | v3.1 | v4.0 |
|--------|------|------|
| Grid CEF denominator | Flat monthly average (Green_Ratio stuck at ~5%) | Hourly load profile (Green_Ratio reflects real variation) |
| K-Factor | No validation | Sanity check with warning |
| Data sources | NASA only | electricityMap → MEE → NASA fallback chain |
| Credit grading | Arbitrary 38%/33% savings thresholds | Savings-significance: saved_ci_low>0=A, uncertain=B, none=C |
| ZKP | SHA-256 hash (not real ZKP) | HMAC-SHA256 signed assertions with verification |
| Data provenance | None | InputManifest with source-level hashes |
| Calculation audit | Hash chain only | CalculationReceipt with intermediate checkpoints |
| Verification | Not possible | `python -m trust.verify` |
| Additionality | Not assessed | Three-test framework |
| Double counting | No prevention | Unique credit IDs + append-only registry |
| Architecture | Single file (1000+ lines) | Modular: config/data_sources/engine/trust/credit/api |
| Parameters | Hardcoded | Externalized to config/params.yaml |
| API | input() interactive | run_lca_accounting() programmatic |
| Tests | 116 | 150 (34 new v4 tests) |

## Documentation

- `Plans.md` — Industrial credibility improvement plan (5 phases, 23 tasks, all completed)
- `docs/lca-technical-report.md` — Technical implementation report with innovation points
- `docs/lca-critical-analysis.md` — Critical analysis and fix proposals
- `docs/lca-deep-critique.md` — Deep critique with innovation proposals
- `docs/lca-literature-review.md` — LCA literature review (32 papers, 7 categories)
- `docs/subtask2-literature-review.md` — Subtask 2 literature review (RL + LLM for EV charging)
