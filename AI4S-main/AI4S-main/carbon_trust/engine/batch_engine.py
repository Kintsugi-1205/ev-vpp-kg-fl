"""V4 batch LCA engine — processes all four EV charging scenarios.

Entry point: run_lca_with_dashboard(df_cef, accounting_date)

Runs the full multi-perspective carbon accounting pipeline for Office,
Residential, Commercial, and Highway datasets, including:
  - Physical loss modeling (battery thermal, BMS, dynamic grid loss)
  - Carbon flow tracing (6 sources + manufacturing)
  - Monte Carlo uncertainty quantification (1000 sims / episode)
  - v4.2 grid-average + ranking credit grading
  - v4.3 additionality assessment (three-test framework)
  - Anti-double-counting credit registration
  - Morris global sensitivity analysis
  - SHA-256 hash chain provenance
"""
from __future__ import annotations

import os

import numpy as np
import pandas as pd

from infrastructure.config.constants import (
    SCENARIO_CONFIGS, EV_BATTERY_CAPACITY_KWH,
    BMS_COOLING_BASE_KW, BMS_COOLING_TEMP_THRESHOLD, BMS_COOLING_TEMP_SCALE,
    CONSUMPTION_AVG_CEF, MEF_BASE, BASELINE_GRID_SHANGHAI,
    LCA_MFG_FACTOR, LCA_CYCLE_LIFE, LCA_DOD, LCA_RECYCLING_CREDIT,
    LCA_GRID_AVG_SH, LCA_COAL_BASELINE, LCA_AMORTIZED_MFG_FACTOR,
)
from carbon_trust.engine.physical_models import (
    temperature_adjusted_r, soc_adjusted_r, dynamic_grid_loss,
)
from carbon_trust.engine.monte_carlo import run_monte_carlo_single_episode
from carbon_trust.engine.sensitivity import run_morris_sensitivity
from carbon_trust.trust.hash_chain import build_hash_chain
from carbon_trust.trust.signed_assertion import create_green_ratio_assertion
from carbon_trust.credit.grading import grade_credit_ci_based, apply_ranking_overlay
from carbon_trust.credit.additionality import assess_additionality
from carbon_trust.credit.anti_double_count import generate_unique_credit_id, register_credit

# Manufacturing carbon parameters (LFP, net of recycling credit)
# All values sourced from config/constants.py — single source of truth
LCA_PARAMS: dict = {
    'mfg_factor':      LCA_MFG_FACTOR,
    'cycle_life':      LCA_CYCLE_LIFE,
    'dod':             LCA_DOD,
    'recycling_credit': LCA_RECYCLING_CREDIT,
    'grid_avg_sh':     LCA_GRID_AVG_SH,
    'coal_baseline':   LCA_COAL_BASELINE,
}

# Source-specific lifecycle CEFs for carbon flow tracing
_CF_SOURCE_CEF: dict = {
    'Coal':    775 * 1.10,
    'Gas':     400 * 1.15,
    'Nuclear':  12 * 1.05,
    'Hydro':    20 * 1.20,
    'Wind':     11 * 1.10,
    'Solar':    40 * 1.10,
}

_DATASETS: dict = {
    'Office':      'data/EV_Dataset_Office.csv',
    'Residential': 'data/EV_Dataset_Residential.csv',
    'Commercial':  'data/EV_Dataset_Commercial.csv',
    'Highway':     'data/EV_Dataset_Highway.csv',
}



# ---------------------------------------------------------------------------
# V5 重构入口: run_batch_lca (Protocol 注入, 返回结构化结果, 不写文件)
# ---------------------------------------------------------------------------

from carbon_trust.engine.contracts import BatchLcaResult, ScenarioResult
from carbon_trust.credit.protocols import CreditGrader, AdditionalityAssessor, CreditRegistry
from carbon_trust.trust.protocols import HashChainBuilder
from typing import Sequence, Optional


def _process_single_scenario(
    df: pd.DataFrame,
    cef_curve: pd.DataFrame,
    scenario_config: dict,
    scenario_name: str,
    accounting_date: str,
    amortized_mfg_factor: float,
    grader: CreditGrader,
    assessor: AdditionalityAssessor,
    registry: CreditRegistry,
    chain_builder: HashChainBuilder,
) -> ScenarioResult:
    """Process a single scenario and return ScenarioResult.

    Pure function: no print/IO side effects. All dependencies injected.

    Args:
        df: Raw episode data (already loaded from CSV)
        cef_curve: 24-row hourly CEF curve
        scenario_config: Physical parameters (grid_loss_base, r_batt_ref, etc.)
        scenario_name: Name of the scenario (e.g., 'Office')
        accounting_date: ISO date string
        amortized_mfg_factor: Pre-computed amortized manufacturing factor
        grader: CreditGrader protocol
        assessor: AdditionalityAssessor protocol
        registry: CreditRegistry protocol
        chain_builder: HashChainBuilder protocol

    Returns:
        ScenarioResult with report DataFrame and aggregates
    """
    # A. Physical sort and time integration
    df = df.sort_values(by=['Episode_ID', 'TimeOfDay_s'])
    raw_dt = df.groupby('Episode_ID')['TimeOfDay_s'].diff()

    def _typical_dt(s):
        if len(s) <= 1:
            return 1.0
        d = s.diff().dropna()
        pos = d[d > 0]
        return pos.mean() if len(pos) > 0 else 1.0

    ep_typical_dt = df.groupby('Episode_ID')['TimeOfDay_s'].transform(_typical_dt)
    raw_dt = raw_dt.fillna(ep_typical_dt)
    raw_dt = raw_dt.where(raw_dt > 0, raw_dt + 86400)
    df['dt'] = raw_dt.clip(upper=60)

    # B. Dynamic charger efficiency
    def get_dynamic_eff(row):
        base = 0.96 if row['Charger_Type_Code'] == 3 else (
            0.94 if row['Charger_Type_Code'] == 2 else 0.90)
        load_rate = np.clip(row['Power_kW'] / row['Rated_Power_kW'], 0.1, 1.0)
        return base * (1 - 0.05 * (1 - load_rate)**2)

    df['Charger_Eff'] = df.apply(get_dynamic_eff, axis=1)

    # C. Temperature + SOC dual-correction + time-varying grid loss
    df['Hour'] = (df['TimeOfDay_s'] // 3600).astype(int) % 24
    df = pd.merge(df, cef_curve, on='Hour', how='left')

    temp_c = df['T2M'].fillna(25.0)
    r_temp = temperature_adjusted_r(scenario_config['r_batt_ref'], temp_c, scenario_config['r_batt_temp_ref'])

    if 'SOC_percent' in df.columns:
        df['SOC_Estimated'] = np.clip(df['SOC_percent'] / 100.0, 0.05, 0.95)
    else:
        df['Cumulative_Energy'] = df.groupby('Episode_ID')['Power_kW'].transform(
            lambda x: (x * (df.loc[x.index, 'dt'] / 3600.0)).cumsum())
        df['SOC_Estimated'] = np.clip(
            df['Cumulative_Energy'] / EV_BATTERY_CAPACITY_KWH, 0.05, 0.95)

    r_adjusted = soc_adjusted_r(r_temp, df['SOC_Estimated'])
    df['Batt_Loss_kWh'] = (df['Current_A']**2 * r_adjusted * (df['dt'] / 3600)) / 1000.0

    temp_excess = (temp_c - BMS_COOLING_TEMP_THRESHOLD).clip(lower=0)
    bms_cooling_kw = BMS_COOLING_BASE_KW + BMS_COOLING_TEMP_SCALE * temp_excess
    df['BMS_Loss_kWh'] = bms_cooling_kw * (df['dt'] / 3600.0)
    df['Net_Energy_kWh'] = df['Power_kW'] * (df['dt'] / 3600.0)

    load_factor = df['Load_Factor'].fillna(0.5)
    df['Grid_Loss'] = dynamic_grid_loss(scenario_config['grid_loss_base'], load_factor)
    df['Grid_Demand_kWh'] = (
        (df['Net_Energy_kWh'] + df['Batt_Loss_kWh'] + df['BMS_Loss_kWh'])
        / (df['Charger_Eff'] * (1 - df['Grid_Loss']))
    )

    # D. Multi-perspective LCA carbon accounting
    df['CEF_Gen_g_kWh'] = df['CEF_Gen_g_kWh'].fillna(LCA_PARAMS['grid_avg_sh'])
    df['CEF_Consumption_g_kWh'] = df['CEF_Consumption_g_kWh'].fillna(CONSUMPTION_AVG_CEF)
    df['CEF_MEF_g_kWh'] = df['CEF_MEF_g_kWh'].fillna(MEF_BASE)

    df['LCA_Gen_Carbon_g'] = (
        df['Grid_Demand_kWh'] * df['CEF_Gen_g_kWh']
        + df['Net_Energy_kWh'] * amortized_mfg_factor)
    df['LCA_Consumption_Carbon_g'] = (
        df['Grid_Demand_kWh'] * df['CEF_Consumption_g_kWh']
        + df['Net_Energy_kWh'] * amortized_mfg_factor)
    df['LCA_MEF_Carbon_g'] = df['Grid_Demand_kWh'] * df['CEF_MEF_g_kWh']
    df['Baseline_Carbon_g'] = df['Net_Energy_kWh'] * LCA_PARAMS['coal_baseline']

    # Carbon flow tracing — source-specific CEFs
    df['Carbon_Coal_g'] = df['Grid_Demand_kWh'] * df['CF_Coal_Frac'] * _CF_SOURCE_CEF['Coal']
    df['Carbon_Gas_g'] = df['Grid_Demand_kWh'] * df['CF_Gas_Frac'] * _CF_SOURCE_CEF['Gas']
    df['Carbon_Nuclear_g'] = df['Grid_Demand_kWh'] * df['CF_Nuclear_Frac'] * _CF_SOURCE_CEF['Nuclear']
    df['Carbon_Hydro_g'] = df['Grid_Demand_kWh'] * df['CF_Hydro_Frac'] * _CF_SOURCE_CEF['Hydro']
    df['Carbon_Wind_g'] = df['Grid_Demand_kWh'] * df['CF_Wind_Frac'] * _CF_SOURCE_CEF['Wind']
    df['Carbon_Solar_g'] = df['Grid_Demand_kWh'] * df['CF_Solar_Frac'] * _CF_SOURCE_CEF['Solar']
    df['Carbon_Mfg_g'] = df['Net_Energy_kWh'] * amortized_mfg_factor

    # E. Aggregate per-episode
    report = df.groupby('Episode_ID').agg(
        Total_E_kWh=('Net_Energy_kWh', 'sum'),
        Total_Grid_Demand_kWh=('Grid_Demand_kWh', 'sum'),
        Total_Gen_C_kg=('LCA_Gen_Carbon_g', lambda x: x.sum() / 1000.0),
        Total_Consumption_C_kg=('LCA_Consumption_Carbon_g', lambda x: x.sum() / 1000.0),
        Total_MEF_C_kg=('LCA_MEF_Carbon_g', lambda x: x.sum() / 1000.0),
        Total_Base_C_kg=('Baseline_Carbon_g', lambda x: x.sum() / 1000.0),
        Avg_Green=('Green_Ratio', 'mean'),
        Avg_Temp=('T2M', 'mean'),
        Avg_SOC=('SOC_Estimated', 'mean'),
        Avg_Grid_Loss=('Grid_Loss', 'mean'),
        CF_Coal_kg=('Carbon_Coal_g', lambda x: x.sum() / 1000.0),
        CF_Gas_kg=('Carbon_Gas_g', lambda x: x.sum() / 1000.0),
        CF_Nuclear_kg=('Carbon_Nuclear_g', lambda x: x.sum() / 1000.0),
        CF_Hydro_kg=('Carbon_Hydro_g', lambda x: x.sum() / 1000.0),
        CF_Wind_kg=('Carbon_Wind_g', lambda x: x.sum() / 1000.0),
        CF_Solar_kg=('Carbon_Solar_g', lambda x: x.sum() / 1000.0),
        CF_Mfg_kg=('Carbon_Mfg_g', lambda x: x.sum() / 1000.0),
    ).reset_index()

    report['Intensity_Gen_g_kWh'] = (
        report['Total_Gen_C_kg'] * 1000) / report['Total_E_kWh']
    report['Intensity_Consumption_g_kWh'] = (
        report['Total_Consumption_C_kg'] * 1000) / report['Total_E_kWh']
    report['Intensity_MEF_g_kWh'] = (
        report['Total_MEF_C_kg'] * 1000) / report['Total_E_kWh']
    report['Saved_Gen_kg'] = report['Total_Base_C_kg'] - report['Total_Gen_C_kg']
    report['Saved_Consumption_kg'] = (
        report['Total_Base_C_kg'] - report['Total_Consumption_C_kg'])

    cf_total = (
        report['CF_Coal_kg'] + report['CF_Gas_kg'] + report['CF_Nuclear_kg']
        + report['CF_Hydro_kg'] + report['CF_Wind_kg'] + report['CF_Solar_kg']
        + report['CF_Mfg_kg'])
    report['CF_Coal_Pct'] = (report['CF_Coal_kg'] / cf_total * 100).round(1)
    report['CF_Gas_Pct'] = (report['CF_Gas_kg'] / cf_total * 100).round(1)
    report['CF_Nuclear_Pct'] = (report['CF_Nuclear_kg'] / cf_total * 100).round(1)
    report['CF_Renewable_Pct'] = (
        (report['CF_Wind_kg'] + report['CF_Solar_kg'] + report['CF_Hydro_kg'])
        / cf_total * 100).round(1)
    report['CF_Mfg_Pct'] = (report['CF_Mfg_kg'] / cf_total * 100).round(1)

    # F. Monte Carlo + credit grading + additionality
    report = _grade_and_register(
        report, df, scenario_name, accounting_date,
        amortized_mfg_factor, scenario_config, grader, assessor, registry
    )

    # G. Hash chain provenance
    hash_chain = _build_provenance(report, accounting_date, chain_builder)
    report['Hash_Chain'] = hash_chain

    # Build ScenarioResult
    total_e = report['Total_E_kWh'].sum()
    total_con_c = report['Total_Consumption_C_kg'].sum()
    avg_intensity = (total_con_c * 1000 / total_e) if total_e > 0 else 0.0

    grade_counts = {'A': 0, 'B': 0, 'C': 0}
    for g in report['Credit_Grade']:
        if g in grade_counts:
            grade_counts[g] += 1

    additionality_passed = int(report['Additionality'].sum())

    return ScenarioResult(
        name=scenario_name,
        report=report,
        hash_chain=hash_chain,
        total_energy_kwh=float(total_e),
        total_carbon_kg=float(total_con_c),
        avg_intensity_g_kwh=float(avg_intensity),
        credited_kg=float(report['Credited_kg'].sum()),
        grade_counts=grade_counts,
        additionality_passed=additionality_passed,
    )


def _grade_and_register(
    report: pd.DataFrame,
    df: pd.DataFrame,
    scenario_name: str,
    accounting_date: str,
    amortized_mfg_factor: float,
    scenario_config: dict,
    grader: CreditGrader,
    assessor: AdditionalityAssessor,
    registry: CreditRegistry,
) -> pd.DataFrame:
    """Apply Monte Carlo, credit grading, additionality, and registration.

    Returns report DataFrame with added columns: MC_*, Credit_*, Additionality*.
    """
    avg_grid_demand_ratio = (
        df['Grid_Demand_kWh'].sum() / df['Net_Energy_kWh'].sum()
        if df['Net_Energy_kWh'].sum() > 0 else 1.08)

    mc_results = []
    credit_grades = []
    additionality_results = []
    scenario_avg_intensity = (
        (report['Total_Consumption_C_kg'].sum() * 1000)
        / report['Total_E_kWh'].sum())

    for idx, (_, row) in enumerate(report.iterrows()):
        ep_mask = df['Episode_ID'] == row['Episode_ID']
        actual_eff = df.loc[ep_mask, 'Charger_Eff'].mean() if ep_mask.any() else 0.93
        ep_grid_demand_ratio = (
            row['Total_Grid_Demand_kWh'] / row['Total_E_kWh']
            if row['Total_E_kWh'] > 0 else avg_grid_demand_ratio)
        mc = run_monte_carlo_single_episode(
            energy_kwh=row['Total_E_kWh'],
            grid_demand_kwh=row['Total_E_kWh'] * ep_grid_demand_ratio,
            cef_gen=row['Intensity_Gen_g_kWh'],
            cef_con=row['Intensity_Consumption_g_kWh'],
            mfg_amortized=amortized_mfg_factor,
            episode_id=int(row['Episode_ID']),
            actual_charger_eff=actual_eff,
            scenario_grid_loss_base=scenario_config['grid_loss_base'],
        )
        mc_results.append(mc)
        coal_baseline_intensity = (
            row['Total_Base_C_kg'] * 1000) / row['Total_E_kWh']
        credit = grader.grade(
            saved_kg=row['Saved_Consumption_kg'],
            mc_ci_low=mc['con_ci95_low'],
            mc_ci_high=mc['con_ci95_high'],
            coal_baseline_intensity=coal_baseline_intensity,
            mc_saved_ci_low=mc['saved_con_ci95_low'],
            mc_saved_ci_high=mc['saved_con_ci95_high'],
            grading_baseline=scenario_avg_intensity,
        )
        credit_grades.append(credit)

    report_intensity_col = (
        report['Total_Consumption_C_kg'].values * 1000
        / report['Total_E_kWh'].values).tolist()
    initial_grades = [c.grade for c in credit_grades]
    initial_factors = [c.factor for c in credit_grades]
    final_grades, final_factors = grader.apply_ranking_overlay(
        report_intensity_col, initial_grades, initial_factors)

    for i, (grade, factor) in enumerate(zip(final_grades, final_factors)):
        credit_grades[i].grade = grade
        credit_grades[i].factor = factor

        ep_row = report.iloc[i]
        add_result = assessor.assess(
            green_ratio=ep_row['Avg_Green'],
            avg_carbon_intensity=ep_row['Intensity_Consumption_g_kWh'],
            baseline_intensity=BASELINE_GRID_SHANGHAI,
            scenario_avg_intensity=scenario_avg_intensity,
        )
        additionality_results.append(add_result)

        if credit_grades[i].credited_kg > 0:
            credit_record = registry.generate_id(
                episode_id=int(ep_row['Episode_ID']),
                scenario=scenario_name,
                accounting_date=accounting_date,
            )
            credit_record.credited_kg = credit_grades[i].credited_kg
            credit_record.grade = credit_grades[i].grade
            registry.register(credit_record)

    mc_df = pd.DataFrame(mc_results)
    report['MC_Con_Low'] = mc_df['con_ci95_low']
    report['MC_Con_High'] = mc_df['con_ci95_high']
    report['MC_Gen_Low'] = mc_df['gen_ci95_low']
    report['MC_Gen_High'] = mc_df['gen_ci95_high']
    report['Credit_Grade'] = [c.grade for c in credit_grades]
    report['Credit_Factor'] = [c.factor for c in credit_grades]
    report['CI_Width_Ratio'] = [c.ci_width_ratio for c in credit_grades]
    report['Credited_kg'] = [c.credited_kg for c in credit_grades]
    report['Additionality'] = [a.is_additional for a in additionality_results]
    report['Additionality_Score'] = [a.score for a in additionality_results]

    report = report.sort_values(by='Intensity_Consumption_g_kWh')
    return report


def _build_provenance(
    report: pd.DataFrame,
    accounting_date: str,
    chain_builder: HashChainBuilder,
) -> list[str]:
    """Build hash chain for carbon footprint provenance.

    Returns list of hash strings (one per episode).
    """
    episodes_for_chain = [
        {
            'episode_id': int(row['Episode_ID']),
            'intensity_gen': row['Intensity_Gen_g_kWh'],
            'intensity_con': row['Intensity_Consumption_g_kWh'],
            'intensity_mef': row['Intensity_MEF_g_kWh'],
            'saved_con_kg': row['Saved_Consumption_kg'],
            'credit_grade': row['Credit_Grade'],
        }
        for _, row in report.iterrows()
    ]
    return chain_builder.build(episodes_for_chain, accounting_date=accounting_date)


def run_batch_lca(
    cef_curve: pd.DataFrame,
    accounting_date: str,
    *,
    grader: CreditGrader,
    assessor: AdditionalityAssessor,
    registry: CreditRegistry,
    chain_builder: HashChainBuilder,
    scenarios: Optional[Sequence[str]] = None,
    run_sensitivity: bool = True,
    verbose: bool = False,
) -> BatchLcaResult:
    """Run multi-perspective LCA for specified scenarios.

    Returns structured BatchLcaResult (not None). Does NOT write CSV files.
    Does NOT print summaries (use report_io.print_console_report for that).

    Args:
        cef_curve: 24-row hourly CEF curve DataFrame
        accounting_date: ISO date string "YYYY-MM-DD"
        grader: CreditGrader protocol for credit grading
        assessor: AdditionalityAssessor protocol for additionality assessment
        registry: CreditRegistry protocol for credit registration
        chain_builder: HashChainBuilder protocol for hash chain provenance
        scenarios: List of scenario names to process (default: all 4)
        run_sensitivity: Whether to run Morris sensitivity analysis
        verbose: Whether to print progress (default: False)

    Returns:
        BatchLcaResult with scenarios dict and optional sensitivity analysis
    """
    if scenarios is None:
        scenarios = list(_DATASETS.keys())

    amortized_mfg_factor = LCA_AMORTIZED_MFG_FACTOR

    if verbose:
        print("\n[3/7] 启动多视角 LCA 物理溯源核算引擎 (含SOC修正 + 碳流追踪)...")

    all_scenario_results: dict[str, ScenarioResult] = {}
    sensitivity_df = None

    for name in scenarios:
        filename = _DATASETS.get(name, f"data/EV_Dataset_{name}.csv")
        if not os.path.exists(filename):
            if verbose:
                print(f"  跳过场景 {name}: 未找到文件 {filename}")
            continue

        df = pd.read_csv(filename)
        conf = SCENARIO_CONFIGS.get(name, SCENARIO_CONFIGS['Office'])

        # Delegate to pure function
        scenario_result = _process_single_scenario(
            df=df,
            cef_curve=cef_curve,
            scenario_config=conf,
            scenario_name=name,
            accounting_date=accounting_date,
            amortized_mfg_factor=amortized_mfg_factor,
            grader=grader,
            assessor=assessor,
            registry=registry,
            chain_builder=chain_builder,
        )
        all_scenario_results[name] = scenario_result

        # H. Morris sensitivity (first scenario only, as representative)
        if run_sensitivity and name == scenarios[0]:
            if verbose:
                print("[6/7] 执行 Morris 全局敏感性分析...")
            sample_row = scenario_result.report.iloc[len(scenario_result.report) // 2]
            sensitivity_df = run_morris_sensitivity(
                energy_kwh=sample_row['Total_E_kWh'],
                cef_gen=sample_row['Intensity_Gen_g_kWh'],
                cef_con=sample_row['Intensity_Consumption_g_kWh'],
            )

    return BatchLcaResult(
        scenarios=all_scenario_results,
        accounting_date=accounting_date,
        sensitivity=sensitivity_df,
    )


# ---------------------------------------------------------------------------
# Deprecation shim: run_lca_with_dashboard (wraps run_batch_lca for compatibility)
# ---------------------------------------------------------------------------

def run_lca_with_dashboard(df_cef: pd.DataFrame, accounting_date: str = "") -> None:
    """Deprecated: Use run_batch_lca() instead.

    Compatibility shim that calls run_batch_lca() internally and writes
    CSV files for backward compatibility. Will be removed in v6.0.
    """
    import warnings
    from credit.grading import grade_credit_ci_based, apply_ranking_overlay
    from credit.additionality import assess_additionality
    from credit.anti_double_count import generate_unique_credit_id, register_credit
    from trust.hash_chain import build_hash_chain
    from engine.report_io import write_csv_results, print_console_report

    warnings.warn(
        "run_lca_with_dashboard is deprecated, use run_batch_lca instead",
        DeprecationWarning,
        stacklevel=2,
    )

    class _GraderAdapter:
        def grade(self, **kwargs):
            return grade_credit_ci_based(**kwargs)
        def apply_ranking_overlay(self, intensities, grades, factors):
            return apply_ranking_overlay(intensities, grades, factors)

    class _AssessorAdapter:
        def assess(self, **kwargs):
            return assess_additionality(**kwargs)

    class _RegistryAdapter:
        def generate_id(self, **kwargs):
            return generate_unique_credit_id(**kwargs)
        def register(self, record):
            return register_credit(record)

    class _ChainBuilderAdapter:
        def build(self, episodes, accounting_date=""):
            return build_hash_chain(episodes, accounting_date)

    result = run_batch_lca(
        cef_curve=df_cef,
        accounting_date=accounting_date,
        grader=_GraderAdapter(),
        assessor=_AssessorAdapter(),
        registry=_RegistryAdapter(),
        chain_builder=_ChainBuilderAdapter(),
        scenarios=None,
        run_sensitivity=True,
        verbose=True,
    )

    for scenario_result in result.scenarios.values():
        print_console_report(scenario_result)
        write_csv_results(scenario_result)

