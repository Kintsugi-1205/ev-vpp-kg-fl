"""
EV-VPP 跨机构联邦治理端到端演示。

运行目标：
1. VPP 登记数据使用授权；
2. 智能合约登记数据贡献并生成初始优先权；
3. 合约下发联邦训练任务；
4. 模拟提交模型验证结果；
5. 按贡献分完成收益和调度优先权结算；
6. 电网侧获得碳足迹核算报告；
7. 校验本地链式账本是否完整。
"""

from __future__ import annotations

import json
import os
from typing import Dict

import pandas as pd

from governance_core.blockchain_ledger import BlockchainLedger
from governance_core.carbon_accounting import CarbonAccountingService
from client import VPPClient
from governance import DataUsagePolicy, GovernanceContract
from project_paths import data_path


SITE_CONFIGS = {
    "VPP_01_Commercial": data_path("EV_Dataset_Commercial.csv"),
    "VPP_02_Highway": data_path("EV_Dataset_Highway.csv"),
    "VPP_03_Office": data_path("EV_Dataset_Office.csv"),
    "VPP_04_Residential": data_path("EV_Dataset_Residential.csv"),
}


def count_extreme_scene(csv_file: str) -> int:
    """统计极端场景样本数，用于贡献评分。"""
    if not os.path.exists(csv_file):
        return 0
    df = pd.read_csv(csv_file, usecols=["Weather_Code", "Human_Interference_Flag"])
    weather_extreme = df["Weather_Code"].fillna(1).astype(int) >= 4
    human_interference = df["Human_Interference_Flag"].fillna(0).astype(int) > 0
    return int((weather_extreme | human_interference).sum())


def count_records(csv_file: str) -> int:
    """统计 CSV 数据量，避免为了计数加载全部大文件到内存。"""
    if not os.path.exists(csv_file):
        return 0
    with open(csv_file, "r", encoding="utf-8") as f:
        return max(0, sum(1 for _ in f) - 1)


def load_quality_scores() -> Dict[str, float]:
    """读取子任务 2 生成的数据质量分；没有文件时使用默认值。"""
    score_file = data_path("vpp_scores.json")
    if not os.path.exists(score_file):
        return {}
    with open(score_file, "r", encoding="utf-8") as f:
        raw_scores = json.load(f)

    # 将 VPP_Commercial 这类名称映射到主流程中的 VPP_01_Commercial。
    mapped = {}
    for site_id in SITE_CONFIGS:
        for key, value in raw_scores.items():
            if key.split("_")[-1] in site_id:
                mapped[site_id] = float(value)
    return mapped


def main() -> None:
    ledger = BlockchainLedger("output_viz/governance_ledger.jsonl")
    contract = GovernanceContract(capacity_threshold=100.0, quality_threshold=0.8, ledger=ledger)
    carbon_service = CarbonAccountingService()

    quality_scores = load_quality_scores()
    vpp_clients = {}
    current_time_s = 45000

    print("====== EV-VPP 跨机构联邦治理闭环演示 ======")

    # 1. VPP 登记数据使用授权，并向合约上报可调容量与质量分。
    for vpp_id, csv_file in SITE_CONFIGS.items():
        print(f"\n[治理] 初始化 {vpp_id}")
        client = VPPClient(vpp_id=vpp_id, dataset_path=csv_file)
        client.data_quality_score = quality_scores.get(vpp_id, 0.85)
        vpp_clients[vpp_id] = client

        policy = DataUsagePolicy(
            scope="仅用于 EV 聚合行为建模、联邦训练、碳足迹核算与调度优先权结算",
            retention_days=30,
            allow_model_training=True,
            allow_carbon_accounting=True,
            raw_data_export_allowed=False,
        )
        contract.register_data_usage_policy(vpp_id, policy)
        client.upload_to_contract(contract, current_time_s=current_time_s)

    # 2. 合约下发联邦训练任务。
    task = contract.create_training_task(
        participants=list(SITE_CONFIGS.keys()),
        model_version="federated-kg-v1",
        rounds=5,
        local_epochs=2,
        metric_name="mae",
    )
    print(f"\n[合约] 已创建训练任务: {task.task_id}")

    # 3. 演示提交验证结果。真实场景中这里应接入 subtask2_demo.py 输出的验证指标。
    simulated_metrics = {
        "VPP_01_Commercial": (0.82, 1.00),
        "VPP_02_Highway": (0.75, 0.98),
        "VPP_03_Office": (0.92, 1.05),
        "VPP_04_Residential": (0.70, 0.94),
    }
    for vpp_id, (metric_value, baseline_value) in simulated_metrics.items():
        result = contract.submit_validation_result(
            task_id=task.task_id,
            vpp_id=vpp_id,
            metric_value=metric_value,
            baseline_metric_value=baseline_value,
        )
        print(f"[验证] {vpp_id} MAE={metric_value}, 基线={baseline_value}, 改进={result['validation_improvement']}")

    # 4. 计算贡献分并完成价值共享结算。
    capacities = {}
    for vpp_id, csv_file in SITE_CONFIGS.items():
        contract.calculate_contribution_and_settle(
            vpp_id=vpp_id,
            record_count=count_records(csv_file),
            extreme_scene_count=count_extreme_scene(csv_file),
            task_id=task.task_id,
        )
        capacities[vpp_id] = vpp_clients[vpp_id].get_realtime_capacity(current_time_s=current_time_s)

    print("\n[结算] 贡献评分与价值共享结果")
    for vpp_id in SITE_CONFIGS:
        settlement = contract.settlement_results[vpp_id]
        amount = contract.value_settlement.settle_amount(settlement)
        print(
            f"  - {vpp_id}: 贡献分={settlement.contribution_score}, "
            f"优先权积分={settlement.priority_credit}, 收益比例={settlement.revenue_share}, "
            f"结算金额={amount}, 碳核算额度={settlement.carbon_service_quota}"
        )

    # 5. 输出下游调度优先权 Mask。
    final_mask = contract.emit_priority_mask(list(SITE_CONFIGS.keys()))
    print(f"\n[调度] Priority_Mask = {final_mask}")

    # 6. 电网侧获取碳核算结果。
    grid_green_ratio = 0.55
    carbon_records = carbon_service.make_records_from_capacity(
        capacities_kw=capacities,
        grid_green_ratio=grid_green_ratio,
        duration_h=0.5,
        hour=12,
    )
    carbon_summary = carbon_service.summarize(carbon_records)
    print("\n[碳核算] 当前时间片碳足迹")
    for vpp_id, summary in carbon_summary.items():
        print(
            f"  - {vpp_id}: 电量={summary.total_energy_kwh} kWh, "
            f"排放={summary.total_emission_kg} kgCO2, "
            f"平均碳强度={summary.avg_intensity_g_per_kwh} gCO2/kWh"
        )

    # 7. 校验账本完整性。
    print(f"\n[审计] 账本路径: {ledger.ledger_path}")
    print(f"[审计] 区块数量: {len(ledger.blocks)}")
    print(f"[审计] 链式哈希校验: {'通过' if ledger.verify_chain() else '失败'}")


if __name__ == "__main__":
    main()
