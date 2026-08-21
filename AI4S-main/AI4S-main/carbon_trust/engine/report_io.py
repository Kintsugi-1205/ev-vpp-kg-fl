"""Report IO — CSV writing and console reporting.

Extracted from engine/batch_engine.py to separate IO concerns from computation.
These functions are called by the composition root or CLI scripts, NOT by the
engine core (which returns structured data via engine.contracts).
"""
from __future__ import annotations

import os

from carbon_trust.engine.contracts import ScenarioResult


def write_csv_results(sr: ScenarioResult, out_dir: str = ".") -> None:
    """Write scenario report DataFrame to CSV file.

    Produces byte-identical output to the old run_lca_with_dashboard behavior:
    - File: {out_dir}/LCA_Result_{name}.csv
    - No row index (index=False)

    Args:
        sr: Scenario result containing the report DataFrame
        out_dir: Output directory (default: current directory)
    """
    csv_path = os.path.join(out_dir, f"LCA_Result_{sr.name}.csv")
    sr.report.to_csv(csv_path, index=False)


def print_console_report(sr: ScenarioResult) -> None:
    """Print scenario summary to console.

    Replaces the print statements from run_lca_with_dashboard.
    Handles empty reports gracefully (no crash).

    Args:
        sr: Scenario result to report
    """
    print(f"\n{'='*120}")
    print(f"  场景: {sr.name}")
    print(f"  核算日期: {sr.accounting_date if hasattr(sr, 'accounting_date') else 'N/A'}")
    print(f"{'='*120}")

    # Aggregates
    print(f"  总能耗: {sr.total_energy_kwh:.1f} kWh")
    print(f"  总碳排放: {sr.total_carbon_kg:.1f} kg CO2")
    print(f"  平均碳强度: {sr.avg_intensity_g_kwh:.1f} g/kWh")
    print(f"  信用减排: {sr.credited_kg:.3f} kg")

    # Grade distribution
    grades = sr.grade_counts
    print(f"  评级分布: A={grades.get('A', 0)} | B={grades.get('B', 0)} | C={grades.get('C', 0)}")
    print(f"  额外性通过: {sr.additionality_passed}/{len(sr.report)} episodes")

    # Hash chain
    if sr.hash_chain:
        print(f"  哈希链: 起点={sr.hash_chain[0][:16]}... 终点={sr.hash_chain[-1][:16]}...")

    print(f"{'-'*120}")

    # Best/worst episodes (skip if report is empty)
    if len(sr.report) == 0:
        print("  (报告为空)")
        return

    best = sr.report.head(1).iloc[0]
    worst = sr.report.tail(1).iloc[0]

    # Check if required columns exist before printing
    required_cols = ['Episode_ID', 'Intensity_Consumption_g_kWh', 'Intensity_MEF_g_kWh',
                     'Credit_Grade', 'Credited_kg', 'CF_Coal_Pct', 'CF_Renewable_Pct']

    if all(col in sr.report.columns for col in required_cols):
        print(f"  [低碳冠军] ID:{int(best['Episode_ID']):03d} | "
              f"用电侧:{best['Intensity_Consumption_g_kWh']:5.1f}g/kWh | "
              f"MEF:{best['Intensity_MEF_g_kWh']:5.1f}g/kWh | "
              f"积分:{best['Credit_Grade']}({best['Credited_kg']:.3f}kg) | "
              f"碳流:煤{best['CF_Coal_Pct']:.0f}%再{best['CF_Renewable_Pct']:.0f}%")
        print(f"  [高碳预警] ID:{int(worst['Episode_ID']):03d} | "
              f"用电侧:{worst['Intensity_Consumption_g_kWh']:5.1f}g/kWh | "
              f"MEF:{worst['Intensity_MEF_g_kWh']:5.1f}g/kWh | "
              f"积分:{worst['Credit_Grade']}({worst['Credited_kg']:.3f}kg) | "
              f"碳流:煤{worst['CF_Coal_Pct']:.0f}%再{worst['CF_Renewable_Pct']:.0f}%")
    else:
        print("  (报告列不完整，跳过详细统计)")

    print(f"{'='*120}\n")
