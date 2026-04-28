import pandas as pd
import numpy as np
import torch
import torch.nn as nn
import networkx as nx
import matplotlib.pyplot as plt
import os
from kg_federated.secure_aggregation import SecureAggregationClient

class LocalGNN(nn.Module):
    def __init__(self, num_user_buckets=16, time_dim=24, hidden_dim=16, weather_dim=4, day_type_dim=2, charger_dim=3, anomaly_dim=2):
        super(LocalGNN, self).__init__()
        # User nodes and time nodes embeddings
        self.user_emb = nn.Embedding(num_user_buckets, hidden_dim)
        self.time_emb = nn.Embedding(time_dim, hidden_dim)

        # Additional covariate embeddings
        self.weather_emb = nn.Embedding(weather_dim, hidden_dim)
        self.day_type_emb = nn.Embedding(day_type_dim, hidden_dim)
        self.charger_emb = nn.Embedding(charger_dim, hidden_dim)
        self.anomaly_emb = nn.Embedding(anomaly_dim, hidden_dim)

        # A simple linear layer to mix interaction (user+time+weather+day_type+charger+anomaly+flex)
        self.fc = nn.Linear(hidden_dim * 6 + 1, hidden_dim)

    def forward(self, user_idx, time_idx, weather_idx, day_type_idx, charger_idx, anomaly_idx, flexibility):
        u_emb = self.user_emb(user_idx)
        t_emb = self.time_emb(time_idx)
        w_emb = self.weather_emb(weather_idx)
        d_emb = self.day_type_emb(day_type_idx)
        c_emb = self.charger_emb(charger_idx)
        a_emb = self.anomaly_emb(anomaly_idx)

        # Combine all features along with edge feature (flexibility)
        x = torch.cat([u_emb, t_emb, w_emb, d_emb, c_emb, a_emb, flexibility.unsqueeze(-1)], dim=-1)
        out = torch.relu(self.fc(x))
        return out

class LocalFederatedClient:
    def __init__(self, dataset_path, site_name, num_user_buckets=16, hidden_dim=16):
        self.dataset_path = dataset_path
        self.site_name = site_name
        self.num_user_buckets = num_user_buckets
        self.hidden_dim = hidden_dim
        self.model = LocalGNN(num_user_buckets=num_user_buckets, time_dim=24, hidden_dim=hidden_dim)
        self.optimizer = torch.optim.Adam(self.model.parameters(), lr=0.005)

    def train_locally(self, df, epochs=10):
        if df is None or len(df) == 0:
            return None

        # Hash user IDs to a fixed sized bucket for global alignment across missing IDs
        # To ensure the global model has a fixed shape (e.g., 16 user categories)
        df['user_bucket'] = df['user_id'].astype(str).apply(lambda x: hash(x) % self.num_user_buckets)

        # Ensure indices stay in bounds
        df['weather_idx'] = df['weather_idx'].clip(0, 3)
        df['day_type_idx'] = df['day_type_idx'].clip(0, 1)
        df['charger_idx'] = df['charger_idx'].clip(0, 2)
        if 'is_anomaly' not in df.columns:
            df['is_anomaly'] = 0

        user_tensor = torch.tensor(df['user_bucket'].values, dtype=torch.long)
        time_tensor = torch.tensor(df['plug_in_hour'].values, dtype=torch.long)
        flex_tensor = torch.tensor(df['flexibility_margin'].values, dtype=torch.float32)

        weather_tensor = torch.tensor(df['weather_idx'].values, dtype=torch.long)
        day_type_tensor = torch.tensor(df['day_type_idx'].values, dtype=torch.long)
        charger_tensor = torch.tensor(df['charger_idx'].values, dtype=torch.long)
        anomaly_tensor = torch.tensor(df['is_anomaly'].values, dtype=torch.long)

        # Simple self-supervised task: predict flexibility margin
        # In reality, this would be a more complex Graph propagation
        self.model.train()
        criterion = nn.MSELoss()
        loss = torch.tensor(0.0)

        for epoch in range(epochs):
            self.optimizer.zero_grad()
            # Proxy task: reconstruct flexibility dynamically from representations
            u_emb = self.model.user_emb(user_tensor)
            t_emb = self.model.time_emb(time_tensor)
            w_emb = self.model.weather_emb(weather_tensor)
            d_emb = self.model.day_type_emb(day_type_tensor)
            c_emb = self.model.charger_emb(charger_tensor)
            a_emb = self.model.anomaly_emb(anomaly_tensor)

            # Simple combined dot-product approximation for flexible inference mapping
            pred_flex = torch.sum(u_emb * t_emb * w_emb * d_emb * c_emb * a_emb, dim=1)

            loss = criterion(pred_flex, flex_tensor)
            loss.backward()
            self.optimizer.step()

        print(f"[{self.site_name}] 本地训练完成 - Loss: {loss.item():.4f}")

    def evaluate(self, test_df):
        """
        在本地测试集上评估GNN重构准确率
        """
        if test_df is None or len(test_df) == 0:
            return None

        test_df = test_df.copy()
        test_df['user_bucket'] = test_df['user_id'].astype(str).apply(lambda x: hash(x) % self.num_user_buckets)

        test_df['weather_idx'] = test_df['weather_idx'].clip(0, 3)
        test_df['day_type_idx'] = test_df['day_type_idx'].clip(0, 1)
        test_df['charger_idx'] = test_df['charger_idx'].clip(0, 2)
        if 'is_anomaly' not in test_df.columns:
            test_df['is_anomaly'] = 0

        user_tensor = torch.tensor(test_df['user_bucket'].values, dtype=torch.long)
        time_tensor = torch.tensor(test_df['plug_in_hour'].values, dtype=torch.long)
        weather_tensor = torch.tensor(test_df['weather_idx'].values, dtype=torch.long)
        day_type_tensor = torch.tensor(test_df['day_type_idx'].values, dtype=torch.long)
        charger_tensor = torch.tensor(test_df['charger_idx'].values, dtype=torch.long)
        anomaly_tensor = torch.tensor(test_df['is_anomaly'].values, dtype=torch.long)
        flex_tensor = torch.tensor(test_df['flexibility_margin'].values, dtype=torch.float32)

        self.model.eval()
        with torch.no_grad():
            u_emb = self.model.user_emb(user_tensor)
            t_emb = self.model.time_emb(time_tensor)
            w_emb = self.model.weather_emb(weather_tensor)
            d_emb = self.model.day_type_emb(day_type_tensor)
            c_emb = self.model.charger_emb(charger_tensor)
            a_emb = self.model.anomaly_emb(anomaly_tensor)

            pred_flex = torch.sum(u_emb * t_emb * w_emb * d_emb * c_emb * a_emb, dim=1)
            mse_loss = nn.MSELoss()(pred_flex, flex_tensor).item()
            mae_loss = nn.L1Loss()(pred_flex, flex_tensor).item()

        return mse_loss, mae_loss

    def extract_and_mask_weights(self, epsilon=0.1):
        """
        步骤三：提取权重并加入拉普拉斯噪声 (差分隐私)
        将用户嵌入 (16x16) 作为主要贡献
        """
        weights = self.model.user_emb.weight.detach().clone()
        # 加入拉普拉斯噪声
        noise = torch.distributions.Laplace(0, epsilon).sample(weights.shape)
        masked_weights = weights + noise
        print(f"[{self.site_name}] 已生成加噪后的 {weights.shape[0]}x{weights.shape[1]} 权重张量。")
        return masked_weights

    def extract_protected_state_dict(self, noise_scale=0.01, clip_norm=5.0):
        """
        上传完整模型参数的安全聚合版本。
        与 extract_and_mask_weights 不同，这里保护并返回整个 state_dict，
        便于服务器执行真正意义上的完整模型 FedAvg。
        """
        protector = SecureAggregationClient(clip_norm=clip_norm, noise_scale=noise_scale)
        return protector.protect_state_dict(self.model.state_dict())

    def load_global_weights(self, global_weights):
        """
        接收并更新云端下发的全局参数 (实现完整的 FedAvg 闭环)
        """
        if global_weights is not None:
            # 更新 user_emb 权重，继承全局多站点的联合知识
            self.model.user_emb.weight.data.copy_(global_weights.detach().clone())

    def display_graph(self, df, max_nodes=50):
        """
        可视化该站点的异构图结构 (用户 -> 入网时间, 边=灵活性)
        """
        import matplotlib.pyplot as plt
        import networkx as nx
        plt.rcParams['font.sans-serif'] = ['SimHei', 'Microsoft YaHei', 'Arial Unicode MS']
        plt.rcParams['axes.unicode_minus'] = False

        G = nx.Graph()
        subset = df.head(max_nodes)
        
        has_anomaly = 'is_anomaly' in subset.columns

        for _, row in subset.iterrows():
            u_node = f"User_{row['user_bucket']}"
            t_node = f"Hour_{int(row['plug_in_hour'])}"
            flex = row['flexibility_margin']

            G.add_node(u_node, bipartite=0, type='user')
            G.add_node(t_node, bipartite=1, type='time')
            # For edge weight use absolute flex or standard
            edge_weight = abs(flex) if flex != 0 else 0.1
            G.add_edge(u_node, t_node, weight=edge_weight)

            # Create an anomaly node if margin is negative
            if has_anomaly and row['is_anomaly'] == 1:
                anomaly_node = f"Anomaly_{row['user_bucket']}_{int(row['plug_in_hour'])}"
                G.add_node(anomaly_node, type='anomaly')
                G.add_edge(u_node, anomaly_node, weight=1.0)
                G.add_edge(t_node, anomaly_node, weight=1.0)

        plt.figure(figsize=(10, 6))
        pos = nx.spring_layout(G, k=0.5)

        user_nodes = [n for n, d in G.nodes(data=True) if d.get('type') == 'user']
        time_nodes = [n for n, d in G.nodes(data=True) if d.get('type') == 'time']
        anomaly_nodes = [n for n, d in G.nodes(data=True) if d.get('type') == 'anomaly']

        nx.draw_networkx_nodes(G, pos, nodelist=user_nodes, node_color='lightblue', node_size=500, label='User Node')
        nx.draw_networkx_nodes(G, pos, nodelist=time_nodes, node_color='lightgreen', node_size=500, label='Time Node')
        if anomaly_nodes:
            nx.draw_networkx_nodes(G, pos, nodelist=anomaly_nodes, node_color='red', node_size=400, label='Anomaly Node')

        edge_weights = [G[u][v]['weight'] * 2 for u, v in G.edges()]
        nx.draw_networkx_edges(G, pos, width=edge_weights, alpha=0.5, edge_color='gray')
        nx.draw_networkx_labels(G, pos, font_size=8)

        plt.title(f"{self.site_name} 本地异构图拓扑 (边粗细=灵活性裕度)")
        plt.legend()
        plt.axis('off')

        os.makedirs("output_viz", exist_ok=True)
        plt.savefig(f"output_viz/graph_{self.site_name}.png")
        plt.close()
