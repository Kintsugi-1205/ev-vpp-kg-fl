"""Composition Root — the single place that knows all concrete implementations.

This module is the **only** module in the codebase that imports from every
subsystem (engine, credit, trust, data_sources, forecast). All other modules
depend on Protocol interfaces, not concrete implementations.

Architecture (v7.0 decoupled):
    ┌─────────────────────────────────────────────────────┐
    │  api/composition.py  ← Composition Root             │
    │  ┌─────────┐  ┌──────────┐  ┌────────┐  ┌────────┐ │
    │  │ engine/ │  │ credit/  │  │ trust/ │  │  data_ │ │
    │  │ (phys)  │  │(Protocol)│  │(Proto) │  │sources/│ │
    │  └─────────┘  └──────────┘  └────────┘  └────────┘ │
    └─────────────────────────────────────────────────────┘

Usage:
    from infrastructure.api.composition import run_lca_accounting, create_lca_pipeline

    result = run_lca_accounting(
        accounting_date="2025-06-15",
        power_data={'Total_GWh': 80.9, 'Coal_GWh': 77.1, ...},
    )

Protocol-based extensibility:
    # Inject custom grading logic
    from infrastructure.api.composition import create_lca_pipeline
    pipeline = create_lca_pipeline(grader=MyCustomGrader())
"""
from __future__ import annotations

import logging
import os
import re
import sys
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# Project root for data file paths
_PROJECT_ROOT = Path(__file__).resolve().parent.parent

# ── Protocol interfaces ──
from carbon_trust.credit.protocols import CreditGrader, AdditionalityAssessor, CreditRegistry
from carbon_trust.trust.protocols import AssertionSigner, HashChainBuilder, LedgerAnchor, PrivateAggregationEngine

# ── Concrete adapters ──
from carbon_trust.credit.adapters import FunctionCreditGrader, FunctionAdditionalityAssessor, FunctionCreditRegistry
from carbon_trust.trust.adapters import FunctionAssertionSigner, FunctionHashChainBuilder, PaillierAggregationAdapter

# ── Validation constants ──
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_REQUIRED_POWER_KEYS = {"Total_GWh"}
_OPTIONAL_POWER_KEYS = {"Coal_GWh", "Wind_GWh", "Solar_GWh", "Gas_GWh", "Nuclear_GWh", "Hydro_GWh"}


@dataclass(frozen=True)
class LcaPipelineComponents:
    """Assembled Protocol instances for the LCA pipeline.

    This is the output of the composition root — a bundle of wired dependencies
    that can be passed to engine functions.
    """

    grader: CreditGrader
    assessor: AdditionalityAssessor
    registry: CreditRegistry
    signer: AssertionSigner
    chain_builder: HashChainBuilder
    ledger_anchor: Optional[LedgerAnchor] = None
    private_aggregator: Optional[PrivateAggregationEngine] = None


def create_lca_pipeline(
    *,
    grader: Optional[CreditGrader] = None,
    assessor: Optional[AdditionalityAssessor] = None,
    registry: Optional[CreditRegistry] = None,
    signer: Optional[AssertionSigner] = None,
    chain_builder: Optional[HashChainBuilder] = None,
    ledger_anchor: Optional[LedgerAnchor] = None,
    private_aggregator: Optional[PrivateAggregationEngine] = None,
) -> LcaPipelineComponents:
    """Assemble the LCA pipeline with concrete Protocol implementations.

    This is the **composition root** — the single place that creates and wires
    all dependencies. Call this to get a fully-wired set of Protocol instances.

    Args:
        grader: Custom CreditGrader (default: FunctionCreditGrader wrapping grade_credit_ci_based)
        assessor: Custom AdditionalityAssessor (default: wraps assess_additionality)
        registry: Custom CreditRegistry (default: wraps generate_unique_credit_id + register_credit)
        signer: Custom AssertionSigner (default: wraps sign_assertion + create_green_ratio_assertion)
        chain_builder: Custom HashChainBuilder (default: wraps build_hash_chain)
        ledger_anchor: Optional tamper-evident ledger anchor implementation
        private_aggregator: Optional HE-based cross-domain aggregation engine

    Returns:
        LcaPipelineComponents with all Protocol instances wired.
    """
    return LcaPipelineComponents(
        grader=grader or FunctionCreditGrader(),
        assessor=assessor or FunctionAdditionalityAssessor(),
        registry=registry or FunctionCreditRegistry(),
        signer=signer or FunctionAssertionSigner(),
        chain_builder=chain_builder or FunctionHashChainBuilder(),
        ledger_anchor=ledger_anchor,
        private_aggregator=private_aggregator or PaillierAggregationAdapter(),
    )


def _validate_accounting_date(accounting_date: str) -> None:
    """Validate accounting_date format (YYYY-MM-DD). Raises ValueError on bad input."""
    if not _DATE_RE.match(accounting_date):
        raise ValueError(
            f"accounting_date must be YYYY-MM-DD, got '{accounting_date}'"
        )
    try:
        datetime.strptime(accounting_date, "%Y-%m-%d")
    except ValueError:
        raise ValueError(
            f"accounting_date '{accounting_date}' is not a valid calendar date"
        )


def _validate_power_data(power_data: dict) -> None:
    """Validate power_data dict has required keys with numeric values."""
    missing = _REQUIRED_POWER_KEYS - set(power_data.keys())
    if missing:
        raise ValueError(f"power_data missing required keys: {missing}")

    all_keys = _REQUIRED_POWER_KEYS | _OPTIONAL_POWER_KEYS
    for key, value in power_data.items():
        if key not in all_keys:
            logger.warning("power_data contains unexpected key '%s' — ignored", key)
        if not isinstance(value, (int, float)):
            raise ValueError(f"power_data['{key}'] must be numeric, got {type(value).__name__}")
        if value < 0:
            raise ValueError(f"power_data['{key}'] must be >= 0, got {value}")


def run_lca_accounting(
    accounting_date: str,
    power_data: dict,
    grid_region: str = "cn-east-shanghai",
    scenarios: Optional[list[str]] = None,
    save_trust_artifacts: bool = True,
    trust_dir: str = "",
    *,
    pipeline: Optional[LcaPipelineComponents] = None,
) -> dict:
    """Run the complete LCA carbon accounting pipeline.

    This is the main entry point for the v7.0 decoupled API. It:
    1. Creates an InputManifest for data provenance
    2. Fetches grid carbon data (with fallback chain)
    3. Runs the LCA calculation engine (physics only)
    4. Applies credit grading via Protocol injection
    5. Assesses additionality via Protocol injection
    6. Registers credits via Protocol injection (anti-double-counting)
    7. Generates signed assertions via Protocol injection
    8. Saves trust artifacts (manifest, receipt, assertions)

    Args:
        accounting_date: Date string "YYYY-MM-DD"
        power_data: Dict with Total_GWh, Coal_GWh, Wind_GWh, Solar_GWh
        grid_region: Grid region identifier
        scenarios: List of scenario names to process (default: all 4)
        save_trust_artifacts: Whether to save manifest/receipt files
        trust_dir: Directory for trust artifacts (default: trust/artifacts)
        pipeline: Pre-assembled LcaPipelineComponents (default: create_lca_pipeline())

    Returns:
        dict with keys: scenarios, manifest, receipt, assertions, summary
    """
    import json
    import hashlib

    import pandas as pd

    from carbon_trust.engine.cef_curve import generate_realtime_carbon_curve, adapt_realtime_to_hourly
    from carbon_trust.engine.batch_engine import run_batch_lca
    from carbon_trust.trust.manifest import InputManifest, DataSourceEntry, create_manifest, hash_file, hash_data
    from carbon_trust.trust.receipt import CalculationReceipt

    # ── Input validation ──
    _validate_accounting_date(accounting_date)
    _validate_power_data(power_data)

    if pipeline is None:
        pipeline = create_lca_pipeline()

    if scenarios is None:
        scenarios = ['Office', 'Residential', 'Commercial', 'Highway']

    if not trust_dir:
        trust_dir = str(_PROJECT_ROOT / "trust" / "artifacts")

    # 1. Create InputManifest
    manifest = create_manifest(accounting_date, grid_region)

    # Add power data source
    power_data_hash = hash_data(json.dumps(power_data, sort_keys=True))
    now_iso = datetime.now(timezone.utc).isoformat()
    manifest.add_source(DataSourceEntry(
        source_name="NBS_Power_Stats",
        source_type="config",
        fetch_url="manual_input",
        fetch_time=now_iso,
        data_hash=power_data_hash,
        data_size_bytes=len(json.dumps(power_data)),
        metadata={'Total_GWh': power_data.get('Total_GWh'), 'Coal_GWh': power_data.get('Coal_GWh')},
    ))

    # 2. Create CalculationReceipt
    params_path = _PROJECT_ROOT / "config" / "params.yaml"
    receipt = CalculationReceipt(
        receipt_id=hashlib.sha256(f"{accounting_date}-{grid_region}".encode()).hexdigest()[:16],
        accounting_date=accounting_date,
        input_manifest_hash="",
        config_hash=hash_file(str(params_path)) if params_path.exists() else "",
        calc_version="",
        parameters_snapshot=power_data,
        result_summary={},
    )

    # 3. Fetch weather and compute CEF curve
    t_date = datetime.strptime(accounting_date, "%Y-%m-%d")

    # Try NASA weather fetch
    weather = None
    try:
        from infrastructure.data_sources.nasa_weather import fetch_nasa_weather
        weather = fetch_nasa_weather(t_date.year, t_date.month)
    except ImportError:
        logger.warning("data_sources.nasa_weather not available, skipping NASA weather")

    if weather is not None:
        manifest.add_source(DataSourceEntry(
            source_name="NASA_POWER",
            source_type="api",
            fetch_url=f"https://power.larc.nasa.gov/api/temporal/hourly/point?start={t_date.year}{t_date.month:02d}&end={t_date.year}{t_date.month:02d}",
            fetch_time=datetime.now(timezone.utc).isoformat(),
            data_hash=hash_data(str(len(weather))),
            data_size_bytes=len(str(weather)),
            metadata={'year': t_date.year, 'month': t_date.month},
        ))

        # Generate v5 288-point 5-min CEF curve, then adapt to 24-point hourly
        # for backward compatibility with batch_engine
        cef_curve_5min = generate_realtime_carbon_curve(weather, power_data, accounting_date)
        cef_curve = adapt_realtime_to_hourly(cef_curve_5min)
        receipt.add_checkpoint("cef_curve_generation",
                             {"weather_rows": len(weather)},
                             {"cef_rows": len(cef_curve)})
    else:
        return {
            'scenarios': {},
            'manifest': manifest,
            'receipt': receipt,
            'assertions': [],
            'summary': {'error': 'Failed to fetch weather data'},
        }

    # 4. Run LCA calculation with Protocol injection
    batch_result = run_batch_lca(
        cef_curve=cef_curve,
        accounting_date=accounting_date,
        grader=pipeline.grader,
        assessor=pipeline.assessor,
        registry=pipeline.registry,
        chain_builder=pipeline.chain_builder,
        scenarios=scenarios,
        run_sensitivity=True,
        verbose=False,
    )

    # 5. Collect results from structured BatchLcaResult (no CSV round-trip)
    all_results: dict[str, pd.DataFrame] = {}
    all_assertions: list[dict] = []

    for scenario_name, scenario_result in batch_result.scenarios.items():
        all_results[scenario_name] = scenario_result.report

        data_file = _PROJECT_ROOT / "data" / f"EV_Dataset_{scenario_name}.csv"
        if data_file.exists():
            manifest.add_source(DataSourceEntry(
                source_name=f"EV_Dataset_{scenario_name}",
                source_type="file",
                fetch_url=str(data_file),
                fetch_time=datetime.now(timezone.utc).isoformat(),
                data_hash=hash_file(str(data_file)),
                data_size_bytes=data_file.stat().st_size,
            ))

        for _, row in scenario_result.report.iterrows():
            assertion = pipeline.signer.create_green_ratio_assertion(
                green_ratio=float(row.get('Avg_Green', 0)),
                threshold=0.30,
                episode_id=int(row.get('Episode_ID', 0)),
                accounting_date=accounting_date,
            )
            if assertion.get('assertion') is not None:
                all_assertions.append(assertion)

    private_aggregation = None
    if pipeline.private_aggregator is not None:
        parties: dict[str, dict[str, float]] = {
            "grid_operator": {},
            "charging_operator": {},
        }
        for df in all_results.values():
            parties["grid_operator"][f"grid_carbon_{len(parties['grid_operator'])}"] = float(
                df.get('Total_Consumption_C_kg', pd.Series(dtype=float)).sum()
            )
            parties["charging_operator"][f"energy_{len(parties['charging_operator'])}"] = float(
                df.get('Total_E_kWh', pd.Series(dtype=float)).sum()
            )
            parties["charging_operator"][f"green_{len(parties['charging_operator'])}"] = float(
                df.get('Avg_Green', pd.Series(dtype=float)).sum()
            )
        private_aggregation = pipeline.private_aggregator.aggregate_named_metrics(parties)
        manifest.add_source(DataSourceEntry(
            source_name="cross_domain_private_aggregation",
            source_type="computed",
            fetch_url="he://paillier/local",
            fetch_time=datetime.now(timezone.utc).isoformat(),
            data_hash=hash_data(json.dumps(private_aggregation, sort_keys=True)),
            data_size_bytes=len(json.dumps(private_aggregation, sort_keys=True)),
            metadata={
                'scheme': private_aggregation.get('scheme'),
                'party_count': private_aggregation.get('party_count'),
                'metric_count': private_aggregation.get('metric_count'),
            },
        ))

    # 6. Finalize manifest and receipt (immutable via dataclasses.replace)
    config_hash = hash_file(str(params_path)) if params_path.exists() else ""
    manifest.config_hash = config_hash
    receipt.input_manifest_hash = manifest.compute_hash()

    result_summary = {}
    for scenario, df in all_results.items():
        total_e = float(df['Total_E_kWh'].sum()) if 'Total_E_kWh' in df.columns else 0.0
        total_c = float(df['Total_Consumption_C_kg'].sum()) if 'Total_Consumption_C_kg' in df.columns else 0.0
        result_summary[scenario] = {
            'total_energy_kwh': total_e,
            'total_carbon_kg': total_c,
            'avg_intensity_g_kwh': (total_c * 1000) / total_e if total_e > 0 else 0.0,
        }
    receipt.result_summary = result_summary
    if private_aggregation is not None:
        receipt.add_checkpoint(
            "private_aggregation",
            {"scenarios": sorted(all_results.keys())},
            private_aggregation,
        )

    ledger_anchor_info = None
    if pipeline.ledger_anchor is not None:
        anchor_payloads = [hash_data(json.dumps(result_summary, sort_keys=True))]
        if private_aggregation is not None:
            anchor_payloads.append(hash_data(json.dumps(private_aggregation, sort_keys=True)))
        ledger_anchor_info = pipeline.ledger_anchor.anchor(
            anchor_payloads,
            timestamp=datetime.now(timezone.utc).isoformat(),
        )
        receipt.add_checkpoint(
            "ledger_anchor",
            {"payload_count": len(anchor_payloads)},
            ledger_anchor_info,
        )

    # 7. Save trust artifacts
    if save_trust_artifacts:
        os.makedirs(trust_dir, exist_ok=True)
        with open(os.path.join(trust_dir, f"{accounting_date}_manifest.json"), 'w') as f:
            f.write(manifest.to_json())
        with open(os.path.join(trust_dir, f"{accounting_date}_receipt.json"), 'w') as f:
            f.write(receipt.to_json())
        with open(os.path.join(trust_dir, f"{accounting_date}_assertions.json"), 'w') as f:
            json.dump(all_assertions, f, indent=2, ensure_ascii=False, default=str)

    # 8. Build summary (safe column access)
    total_credited = 0.0
    for df in all_results.values():
        if 'Credited_kg' in df.columns:
            total_credited += float(df['Credited_kg'].sum())

    summary = {
        'accounting_date': accounting_date,
        'grid_region': grid_region,
        'scenarios_processed': list(all_results.keys()),
        'total_episodes': sum(len(df) for df in all_results.values()),
        'total_energy_kwh': sum(
            float(df['Total_E_kWh'].sum()) for df in all_results.values()
            if 'Total_E_kWh' in df.columns
        ),
        'total_carbon_kg': sum(
            float(df['Total_Consumption_C_kg'].sum()) for df in all_results.values()
            if 'Total_Consumption_C_kg' in df.columns
        ),
        'total_credited_kg': total_credited,
        'trust_artifacts_saved': save_trust_artifacts,
    }
    if private_aggregation is not None:
        summary['private_aggregation'] = private_aggregation
    if ledger_anchor_info is not None:
        summary['ledger_anchor'] = ledger_anchor_info

    return {
        'scenarios': all_results,
        'manifest': manifest,
        'receipt': receipt,
        'assertions': all_assertions,
        'summary': summary,
        'private_aggregation': private_aggregation,
        'ledger_anchor': ledger_anchor_info,
    }
