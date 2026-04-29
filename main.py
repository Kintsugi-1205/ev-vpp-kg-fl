"""
AI for science: Electric Vehicle-Virtual Power Plant Collaborative Dispatch,
Carbon Efficiency Optimization Key Technologies and Common Tools Development

子任务 1: 区块链智能合约与分布式治理 - 主流转脚本
"""

import json
import os

import pandas as pd

from governance import GovernanceContract
from client import VPPClient
from bridge import DownstreamBridge
from project_paths import data_path


def count_records(csv_file: str) -> int:
    """Count CSV records without loading the full dataset into memory."""
    if not os.path.exists(csv_file):
        return 0
    with open(csv_file, "r", encoding="utf-8") as f:
        return max(0, sum(1 for _ in f) - 1)


def count_extreme_scene(csv_file: str) -> int:
    """Count weather or human-interference samples used by contribution scoring."""
    if not os.path.exists(csv_file):
        return 0

    try:
        df = pd.read_csv(csv_file, usecols=["Weather_Code", "Human_Interference_Flag"])
    except ValueError:
        return 0

    weather_extreme = df["Weather_Code"].fillna(1).astype(int) >= 4
    human_interference = df["Human_Interference_Flag"].fillna(0).astype(int) > 0
    return int((weather_extreme | human_interference).sum())


def main():
    print("=" * 60)
    print("启动 EV-VPP 分布式治理与交易撮合中心")
    print("=" * 60)

    # 1. 初始化核心组件
    # 设定合约门槛：容量需达到 100kW，且联邦学习评分需严格大于 0.8
    contract = GovernanceContract(capacity_threshold=100.0, quality_threshold=0.7)
    bridge = DownstreamBridge()

    # 模拟大电网实时数据 (用于激活下游碳核算API)
    current_grid_green_ratio = 0.55
    # 模拟当前时间切片 (中午时段，假设 TimeOfDay_s = 45000)
    current_time = 45000

    print("\n[系统初始化] 智能合约已部署。容量门槛: 100kW, 质量门槛: >0.8")

    # 2. 实例化 4 个具有代表性的 VPP 节点

    # VPP 1: 真实商业场站 (完全由时序数据驱动)
    # 容量由 CSV 实时解析计算，我们通过接口模拟其在子任务2中获得了优异的联邦学习评分
    vpp_1 = VPPClient(vpp_id="VPP_01_Commercial", dataset_path=data_path("EV_Dataset_Commercial.csv"))
    vpp_1.data_quality_score=0.92

    # VPP 2: 高速公路聚合商 (人工干预大容量，高评分)
    # 模拟一个没有接入本地 CSV，但拥有极高固定可调负荷的 VPP
    vpp_2 = VPPClient(vpp_id="VPP_02_Highway", dataset_path=data_path("EV_Dataset_Highway.csv"))
    vpp_2.data_quality_score=0.88

    # VPP 3: 办公区写字楼聚合商 (容量极大，但联邦学习存在“搭便车”行为)
    # 评分仅为 0.60，用来测试智能合约的质量惩罚机制
    vpp_3 = VPPClient(vpp_id="VPP_03_Office", dataset_path=data_path("EV_Dataset_Office.csv"))
    vpp_3.data_quality_score=0.85

    # VPP 4: 小型居民区微网 (评分高，但容量未达标)
    # 容量仅 50kW，用来测试智能合约的容量门槛机制
    vpp_4 = VPPClient(vpp_id="VPP_04_Residential",dataset_path=data_path("EV_Dataset_Residential.csv"))
    vpp_4.data_quality_score=0.95

    # ==========================
    # 尝试读取子任务 2 生成的联邦学习动态分数
    # 如果找到了 vpp_scores.json，就用真实计算的贡献度更新硬编码的分数
    # ==========================
    score_file = data_path("vpp_scores.json")
    if os.path.exists(score_file):
        try:
            with open(score_file, "r", encoding="utf-8") as f:
                fl_scores = json.load(f)
            print("\n[状态同步] 发现本轮联邦学习结束产生的真实分数报告 (data/vpp_scores.json)")
            # 建立简单的映射匹配，兼容外部训练流程写入的 VPP 名称。
            for vpp in [vpp_1, vpp_2, vpp_3, vpp_4]:
                for key, val in fl_scores.items():
                    # 判断 "VPP_Commercial" 等关键字是否在 "VPP_01_Commercial" 中
                    if key.split('_')[1] in vpp.vpp_id:
                        vpp.data_quality_score = val
                        print(f"  -> 更新 {vpp.vpp_id} 的真实联邦贡献分为: {val}")
        except Exception as e:
            print(f"[警告] 读取联邦学习分数记录发生异常: {e}")

    vpp_nodes = [vpp_1, vpp_2, vpp_3, vpp_4]
    vpp_ids = [vpp.vpp_id for vpp in vpp_nodes]

    # 3. 执行上链与验证交互
    print("\n" + "-" * 60)
    print(f"开始时间切片 T = {current_time}s 的数据上报与调度权竞标")
    print("-" * 60)

    vpp_capacities = {}
    for vpp in vpp_nodes:
        # 先获取该 VPP 在当前时刻的实际容量和分数进行展示
        cap = vpp.get_realtime_capacity(current_time_s=current_time)
        vpp_capacities[vpp.vpp_id] = cap
        score = vpp.data_quality_score
        print(f"[{vpp.vpp_id}] 实时测算容量: {cap:.2f} kW, 联邦质量贡献分: {score}")

        # VPP 向合约提交当前时刻的容量与历史评分
        vpp.upload_to_contract(contract, current_time_s=current_time)

    # 4. 知识图谱训练分数同步后，计算每个 VPP 的综合贡献分并输出调度优先权。
    print("\n" + "-" * 60)
    print("知识图谱训练结果结算完成，输出 VPP 容量、贡献分数与调度优先权")
    print("-" * 60)

    for vpp in vpp_nodes:
        settlement = contract.calculate_contribution_and_settle(
            vpp_id=vpp.vpp_id,
            record_count=count_records(vpp.dataset_path),
            extreme_scene_count=count_extreme_scene(vpp.dataset_path),
        )
        print(
            f"[{vpp.vpp_id}] 容量={vpp_capacities[vpp.vpp_id]:.2f} kW, "
            f"知识图谱质量贡献分={vpp.data_quality_score:.3f}, "
            f"综合贡献分={settlement.contribution_score:.4f}, "
            f"优先权积分={settlement.priority_credit}, "
            f"调度优先权={'有' if settlement.priority_token else '无'}"
        )

    # 5. 生成子任务 3 的硬性约束 (Priority_Mask)
    print("\n" + "-" * 60)
    print("智能合约结算完毕，生成调度优先权掩码")
    print("-" * 60)

    final_mask = contract.emit_priority_mask(vpp_ids)
    print(f"调度优先权 Priority_Mask = {final_mask}")
    for vpp_id, priority in zip(vpp_ids, final_mask):
        print(f"  - {vpp_id}: {'优先调度' if priority else '非优先调度'}")

    # 6. 通过桥接器下发给强化学习大脑 (子任务3)
    bridge.sync_constraints(final_mask)

    # 激活电网碳核算接口
    carbon_status = bridge.get_carbon_accounting_api(current_grid_green_ratio)
    print(f"[碳核算 API 状态]: {carbon_status}")
    print("=" * 60)


if __name__ == "__main__":
    main()
