from governance import GovernanceContract
from client import VPPClient
from bridge import DownstreamBridge


def main():
    # 1. 初始化合约与桥接器
    contract = GovernanceContract(capacity_threshold=500, quality_threshold=0.8)
    bridge = DownstreamBridge()

    # 2. 模拟大电网输入：新能源出力占比 [cite: 9]
    grid_green_ratio = 0.45

    # 3. 实例化多个VPP并提交数据 [cite: 5]
    vpp_nodes = [
        VPPClient("VPP_01", dataset_path="EV_Dataset_Commercial.csv"),  # 满足条件
        VPPClient("VPP_02", dataset_path="EV_Dataset_Highway.csv"),  # 容量不足
        VPPClient("VPP_03", dataset_path="EV_Dataset_Office.csv"),
        VPPClient("VPP_04", dataset_path="EV_Dataset_Residential.csv")# 质量不足
    ]

    vpp_ids = [vpp.vpp_id for vpp in vpp_nodes]
    for vpp in vpp_nodes:
        vpp.upload_to_contract(contract)

    # 4. 合约生成 Mask 并通过桥接器同步至子任务3 
    final_mask = contract.emit_priority_mask(vpp_ids)
    bridge.sync_constraints(final_mask)

    # 5. 激活碳核算 
    carbon_info = bridge.get_carbon_accounting_api(grid_green_ratio)
    print(f"电网碳核算状态: {carbon_info}")


if __name__ == "__main__":
    main()