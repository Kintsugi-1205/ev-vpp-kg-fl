"""
VPP-EV LCA 多视角碳核算系统 — 12月数据 CLI 入口
================================================
使用12月电力统计数据 (nbs_stats)。
核心逻辑全部在 engine/ 目录中。
"""
import sys
import os
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from infrastructure.data_sources.nasa_weather import fetch_nasa_weather
from carbon_trust.engine.cef_curve import generate_dynamic_carbon_curve
from carbon_trust.engine.batch_engine import run_batch_lca
from carbon_trust.engine.report_io import write_csv_results, print_console_report
from carbon_trust.credit.grading import grade_credit_ci_based, apply_ranking_overlay
from carbon_trust.credit.additionality import assess_additionality
from carbon_trust.credit.anti_double_count import generate_unique_credit_id, register_credit
from carbon_trust.trust.hash_chain import build_hash_chain
from infrastructure.config.constants import (
    CURTAILMENT_WIND, CURTAILMENT_SOLAR,
    CONSUMPTION_AVG_CEF, FOSSIL_SHARE_IN_CONSUMPTION,
    BASELOAD_NONFOSSIL_CEF, MEF_BASE,
)

# 12月电力统计数据 (来源: 国家统计局月度发电量, 华东电网调度数据)
NBS_STATS_12 = {'Total_GWh': 70.3, 'Coal_GWh': 67.0, 'Wind_GWh': 1.8, 'Solar_GWh': 1.5}


if __name__ == "__main__":
    import urllib3
    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

    print("*" * 80)
    print(" VPP-EV LCA 多视角碳核算系统 v4.0 (12月数据)")
    print("*" * 80)

    nbs_stats = NBS_STATS_12
    coal_share = nbs_stats['Coal_GWh'] / nbs_stats['Total_GWh'] * 100
    print(f"\n  发电侧配置 (12月数据): 煤电 {coal_share:.1f}% | "
          f"弃风{CURTAILMENT_WIND*100:.0f}% | 弃光{CURTAILMENT_SOLAR*100:.0f}%")
    print(f"  残余分解: 煤72% | 气16% | 核8% | 水4%")
    print(f"  用电侧CEF: {CONSUMPTION_AVG_CEF:.0f} g/kWh | "
          f"化石占比: {FOSSIL_SHARE_IN_CONSUMPTION:.0%} | "
          f"基荷非化石下限: {BASELOAD_NONFOSSIL_CEF:.1f} g/kWh")
    print(f"  MEF基准: {MEF_BASE:.0f} g/kWh")
    print(f"  电池净制造: LFP (62-15)={62-15} kgCO2/kWh | SOC修正: +15% @SOC extremes")

    date_str = input("\n请输入核算日期 (YYYY-MM-DD): ")
    try:
        t_date = datetime.strptime(date_str, "%Y-%m-%d")
        weather = fetch_nasa_weather(t_date.year, t_date.month)
        if weather is not None:
            cef_curve = generate_dynamic_carbon_curve(weather, nbs_stats, t_date.day)

            # Protocol adapters for CLI use
            class _Grader:
                def grade(self, **kw): return grade_credit_ci_based(**kw)
                def apply_ranking_overlay(self, *a): return apply_ranking_overlay(*a)
            class _Assessor:
                def assess(self, **kw): return assess_additionality(**kw)
            class _Registry:
                def generate_id(self, **kw): return generate_unique_credit_id(**kw)
                def register(self, r): return register_credit(r)
            class _ChainBuilder:
                def build(self, ep, accounting_date=""): return build_hash_chain(ep, accounting_date)

            result = run_batch_lca(
                cef_curve=cef_curve,
                accounting_date=date_str,
                grader=_Grader(),
                assessor=_Assessor(),
                registry=_Registry(),
                chain_builder=_ChainBuilder(),
                run_sensitivity=True,
                verbose=True,
            )

            for sr in result.scenarios.values():
                print_console_report(sr)
                write_csv_results(sr)

            print("\n[7/7] 全部核算完成。")
    except Exception as e:
        print(f"  [错误] 运行中断: {e}")
        raise
