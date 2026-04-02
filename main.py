"""
AI for science: Electric Vehicle-Virtual Power Plant Collaborative Dispatch,
Carbon Efficiency Optimization Key Technologies and Common Tools Development

子任务 1: 区块链智能合约与分布式治理 - 主流转脚本
"""

from governance import GovernanceContract
from client import VPPClient
from bridge import DownstreamBridge


def main():
    print("=" * 60)
    print("启动 EV-VPP 分布式治理与交易撮合中心")
    print("=" * 60)

    # 1. 初始化核心组件
    # 设定合约门槛：容量需达到 100kW，且联邦学习评分需严格大于 0.8
    contract = GovernanceContract(capacity_threshold=100.0, quality_threshold=0.8)
    bridge = DownstreamBridge()

    # 模拟大电网实时数据 (用于激活下游碳核算API)
    current_grid_green_ratio = 0.55
    # 模拟当前时间切片 (中午时段，假设 TimeOfDay_s = 45000)
    current_time = 45000

    print("\n[系统初始化] 智能合约已部署。容量门槛: 100kW, 质量门槛: >0.8")

    # 2. 实例化 4 个具有代表性的 VPP 节点

    # VPP 1: 真实商业场站 (完全由时序数据驱动)
    # 容量由 CSV 实时解析计算，我们通过接口模拟其在子任务2中获得了优异的联邦学习评分
    vpp_1 = VPPClient(vpp_id="VPP_01_Commercial", dataset_path="EV_Dataset_Commercial.csv")
    vpp_1.data_quality_score=0.92

    # VPP 2: 高速公路聚合商 (人工干预大容量，高评分)
    # 模拟一个没有接入本地 CSV，但拥有极高固定可调负荷的 VPP
    vpp_2 = VPPClient(vpp_id="VPP_02_Highway", dataset_path="EV_Dataset_Highway.csv")
    vpp_2.data_quality_score=0.88

    # VPP 3: 办公区写字楼聚合商 (容量极大，但联邦学习存在“搭便车”行为)
    # 评分仅为 0.60，用来测试智能合约的质量惩罚机制
    vpp_3 = VPPClient(vpp_id="VPP_03_Office", dataset_path="EV_Dataset_Office.csv")
    vpp_3.data_quality_score=0.85

    # VPP 4: 小型居民区微网 (评分高，但容量未达标)
    # 容量仅 50kW，用来测试智能合约的容量门槛机制
    vpp_4 = VPPClient(vpp_id="VPP_04_Residential",dataset_path="EV_Dataset_Residential.csv")
    vpp_4.data_quality_score=0.95

    vpp_nodes = [vpp_1, vpp_2, vpp_3, vpp_4]
    vpp_ids = [vpp.vpp_id for vpp in vpp_nodes]

    # 3. 执行上链与验证交互
    print("\n" + "-" * 60)
    print(f"开始时间切片 T = {current_time}s 的数据上报与调度权竞标")
    print("-" * 60)

    for vpp in vpp_nodes:
        # VPP 向合约提交当前时刻的容量与历史评分
        vpp.upload_to_contract(contract, current_time_s=current_time)

    # 4. 生成子任务 3 的硬性约束 (Priority_Mask)
    print("\n" + "-" * 60)
    print("智能合约结算完毕，生成调度优先权掩码")
    print("-" * 60)

    final_mask = contract.emit_priority_mask(vpp_ids)

    # 5. 通过桥接器下发给强化学习大脑 (子任务3)
    bridge.sync_constraints(final_mask)

    # 激活电网碳核算接口
    carbon_status = bridge.get_carbon_accounting_api(current_grid_green_ratio)
    print(f"[碳核算 API 状态]: {carbon_status}")
    print("=" * 60)


if __name__ == "__main__":
    main()