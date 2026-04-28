import os
import pandas as pd
import numpy as np
import torch
import matplotlib.pyplot as plt
from kg_federated.local_parser import LocalDataParser
from kg_federated.local_gnn import LocalFederatedClient
from project_paths import data_path

# 如果是从外部导入模型训练逻辑，可以将主执行包裹为一个可调用的函数获得权重和分片。
# 这里为了确保脚本独立与连贯，我们直接重现一次小规模的联邦训练提取最终的全局模型，
# 然后合并所有站点的验证集切片进行随机组合和推演。

# 设置全局绘图字体
plt.rcParams['font.sans-serif'] = ['SimHei', 'Microsoft YaHei', 'Arial Unicode MS']
plt.rcParams['axes.unicode_minus'] = False

def main():
    print("====== 启动 全局知识图谱泛化预测分析 (多站点合并) ======")

    # 我们复用已经构建好的 subtask2_demo 流程逻辑和数据切分机制
    from subtask2_demo import main as run_fl_training
    from kg_federated.server_aggregator import ServerAggregator

    site_configs = {
        "VPP_Commercial": data_path("EV_Dataset_Commercial.csv"),
        "VPP_Highway": data_path("EV_Dataset_Highway.csv"),
        "VPP_Office": data_path("EV_Dataset_Office.csv"),
        "VPP_Residential": data_path("EV_Dataset_Residential.csv")
    }

    client_dict = {}
    val_dfs = {}

    print("\n>>>> 正在加载与切分各站点数据集 (用于提取验证集做组合测试) <<<<")
    for site_name, csv_file in site_configs.items():
        if os.path.exists(csv_file):
            df = LocalDataParser(csv_file).process_and_extract_features()
            train_size = int(0.8 * len(df))
            val_size = int(0.1 * len(df))
            # 拿到验证集做缓存
            val_dfs[site_name] = df.iloc[train_size:train_size+val_size].copy()
            # 初始化一个本地客户端承载推断所需的空壳网络
            client_dict[site_name] = LocalFederatedClient(csv_file, site_name, num_user_buckets=16, hidden_dim=16)
        else:
            print(f"[警告] 找不到文件 {csv_file}")

    server = ServerAggregator(num_user_buckets=16, hidden_dim=16)

    print("\n>>>> 正在快速执行 15 轮次联邦图谱汇聚以获取全局参数中心快照 <<<<")
    global_weights = None
    for round_idx in range(15):
        client_weights_round = []
        for site_name, client in client_dict.items():
            if global_weights is not None:
                client.load_global_weights(global_weights)
            # 为了加速演示直接执行少量 epoch
            csv_file = site_configs[site_name]
            train_df = LocalDataParser(csv_file).process_and_extract_features().iloc[:int(0.8*len(LocalDataParser(csv_file).process_and_extract_features()))]
            client.train_locally(train_df, epochs=2)
            masked_weights = client.extract_and_mask_weights(epsilon=0.1)
            client_weights_round.append(masked_weights)
        server.secure_aggregation(client_weights_round)
        global_weights = server.get_global_model()

    print("\n>>>> 图谱聚合完成，开始提取并合成全局盲验证集碎片 <<<<")

    # 每个站点各抽取 25 条，汇成一个 100 条数据的全场景验证组合池
    sample_pool = []

    for site_name, val_df in val_dfs.items():
        sample_part = val_df.sample(n=25, random_state=42).copy()
        sample_part['source_site'] = site_name
        sample_pool.append(sample_part)

    combined_val_df = pd.concat(sample_pool).sample(frac=1, random_state=123).reset_index(drop=True)

    print(f"成功组合 {len(combined_val_df)} 条未知交叉验证数据。")

    # 预处理张量
    combined_val_df['user_bucket'] = combined_val_df['user_id'].astype(str).apply(lambda x: hash(x) % 16)
    combined_val_df['weather_idx'] = combined_val_df['weather_idx'].clip(0, 3)
    combined_val_df['day_type_idx'] = combined_val_df['day_type_idx'].clip(0, 1)
    combined_val_df['charger_idx'] = combined_val_df['charger_idx'].clip(0, 2)

    user_tensor = torch.tensor(combined_val_df['user_bucket'].values, dtype=torch.long)
    time_tensor = torch.tensor(combined_val_df['plug_in_hour'].values, dtype=torch.long)
    weather_tensor = torch.tensor(combined_val_df['weather_idx'].values, dtype=torch.long)
    day_type_tensor = torch.tensor(combined_val_df['day_type_idx'].values, dtype=torch.long)
    charger_tensor = torch.tensor(combined_val_df['charger_idx'].values, dtype=torch.long)

    actual_flex = combined_val_df['flexibility_margin'].values

    # 我们使用 client_dict 里的任意一个骨架来装载 global_weights 执行统一切面预测
    surrogate_client = list(client_dict.values())[0]
    surrogate_client.load_global_weights(global_weights)
    surrogate_client.model.eval()

    with torch.no_grad():
        u_emb = surrogate_client.model.user_emb(user_tensor)
        t_emb = surrogate_client.model.time_emb(time_tensor)
        w_emb = surrogate_client.model.weather_emb(weather_tensor)
        d_emb = surrogate_client.model.day_type_emb(day_type_tensor)
        c_emb = surrogate_client.model.charger_emb(charger_tensor)

        pred_flex = torch.sum(u_emb * t_emb * w_emb * d_emb * c_emb, dim=1).numpy()

    print("正在生成全局知识推想比对图...")

    plt.figure(figsize=(16, 7))
    x_axis = np.arange(len(actual_flex))

    # 给不同站点的来源点标上不同的颜色
    colors = {'VPP_Commercial': 'orange', 'VPP_Highway': 'red', 'VPP_Office': 'green', 'VPP_Residential': 'purple'}

    # 绘制基础预测线和真实线
    plt.plot(x_axis, actual_flex, label='实际裕度 (Ground Truth)', color='royalblue', linewidth=1.5, zorder=1)
    plt.plot(x_axis, pred_flex, label='全局模型预测 (Fed Knowledge Output)', color='crimson', linewidth=2, linestyle='--', zorder=2)

    # 在真实点上打上来源站散点
    for site in colors.keys():
        idx = combined_val_df.index[combined_val_df['source_site'] == site].tolist()
        plt.scatter(idx, actual_flex[idx], color=colors[site], label=f'来源 - {site}', zorder=3, s=50, edgecolor='black', alpha=0.8)

    plt.fill_between(x_axis, actual_flex, pred_flex, color='grey', alpha=0.2)

    mse = np.mean((actual_flex - pred_flex)**2)
    mae = np.mean(np.abs(actual_flex - pred_flex))
    rmse = np.sqrt(mse)

    textstr = f"综合盲测重构统计\n(Global Test 16h):\nRMSE: {rmse:.2f}\nMAE: {mae:.2f}"
    props = dict(boxstyle='round', facecolor='azure', alpha=0.8)
    plt.text(0.015, 0.95, textstr, transform=plt.gca().transAxes, fontsize=12, verticalalignment='top', bbox=props)

    plt.title('横向联邦泛化验证: 全局知识图谱对未知异构混合终端的灵活性推演', fontsize=15, pad=15)
    plt.xlabel('采样综合验证集索引 (Combined Subset Samples)', fontsize=12)
    plt.ylabel('灵活性裕量 (Flexibility Margin)', fontsize=12)
    plt.grid(True, linestyle=':', alpha=0.7)
    plt.legend(loc='lower center', bbox_to_anchor=(0.5, -0.15), ncol=6)

    plt.tight_layout()
    os.makedirs("output_viz", exist_ok=True)
    save_path = "output_viz/global_combined_prediction_vs_actual.png"
    plt.savefig(save_path, dpi=300)
    plt.close()

    print(f"✅ 全局知识图谱混合站点泛化推演对比图表已保存至: {save_path}")

if __name__ == "__main__":
    main()

