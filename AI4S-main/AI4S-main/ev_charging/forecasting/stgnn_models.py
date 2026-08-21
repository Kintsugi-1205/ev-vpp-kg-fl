"""时空 GNN 模型 + LSTM 基线 (用于对照, 证明图结构的价值)。

核心区别:
  · STGNN : 每个时刻先在"站际图"上做消息传递(相邻站互相影响), 再用 GRU 串时间。
            这是真正用上图拓扑 (edge_index) 的范式。
  · LSTM  : 每个站独立跑时序, 完全无视站间关系 (基线)。

两者输入完全相同 (同样的特征、同样的窗口), 唯一差别是 GNN 多了"站际消息传递",
因此性能差异可直接归因于图结构。
"""

from __future__ import annotations

import torch
from torch import nn


# ════════════════════════════════════════════════════════════════════════════
# 图卷积层 (自实现, 不依赖 PyTorch Geometric)
# ════════════════════════════════════════════════════════════════════════════
class GraphConv(nn.Module):
    """一层图卷积 (GCN 风格的邻居聚合, 对称归一化)。

    给定节点特征 H [..., N, C] 和边 edge_index [2, E],
    每个节点把邻居的信息按对称归一化系数聚合过来, 和自己的线性变换相加:
        H_new[i] = W_self · H[i] + W_neigh · Σ_{j∈邻居(i)} (1/√(deg_i·deg_j)) · H[j]

    对称归一化 (D^-1/2 A D^-1/2) 是标准 GCN 做法, 相比简单均值能避免
    高度节点把邻居信号过度稀释, 保留更稳定的谱性质。
    W_self / W_neigh 就是可训练的"串门规则"参数。
    """

    def __init__(self, in_dim: int, out_dim: int):
        super().__init__()
        self.lin_self = nn.Linear(in_dim, out_dim)
        self.lin_neigh = nn.Linear(in_dim, out_dim)

    def forward(self, h: torch.Tensor, edge_index: torch.Tensor, num_nodes: int,
                edge_weight: torch.Tensor | None = None) -> torch.Tensor:
        # h: [B, N, C]  (B 可以是 batch*time 压平后的大批)
        src, dst = edge_index[0], edge_index[1]  # 边: src -> dst
        if edge_weight is None:
            # 对称归一化系数 1/√(deg_dst · deg_src), 按入度计算
            deg = torch.zeros(num_nodes, device=h.device).scatter_add(
                0, dst, torch.ones_like(dst, dtype=torch.float32)
            ).clamp(min=1.0)
            deg_inv_sqrt = deg.pow(-0.5)
            edge_weight = deg_inv_sqrt[src] * deg_inv_sqrt[dst]   # [E]
        # 聚合: 对每个目标节点 dst, 累加 (归一化系数 · 源邻居特征)
        msg = h.index_select(dim=1, index=src) * edge_weight.view(1, -1, 1)  # [B, E, C]
        agg = torch.zeros_like(h)                                            # [B, N, C]
        idx = dst.view(1, -1, 1).expand(h.size(0), -1, h.size(2))
        agg = agg.scatter_add(dim=1, index=idx, src=msg)
        return self.lin_self(h) + self.lin_neigh(agg)


# ════════════════════════════════════════════════════════════════════════════
# 图注意力层 (GAT 风格, 模型自己学"该听哪个邻居", 并融合距离先验)
# ════════════════════════════════════════════════════════════════════════════
class GraphAttention(nn.Module):
    """多头图注意力 (Multi-Head GAT, 融合距离先验)。

    与 GraphConv 的固定权重不同, GAT 让每条边的重要性可学习; 多头则让模型在
    多个子空间里并行学习不同的"邻居关注模式"(有的头关注同类型站, 有的头关注近邻),
    再拼接起来, 表达力远强于单头, 也正是 LSTM 完全没有的"空间选择性聚合"能力:
        e_ij^k = LeakyReLU(aₖᵀ [Wₖ·h_i ‖ Wₖ·h_j])        (第 k 个头的注意力打分)
        α_ij^k = softmax_j(e_ij^k) · 距离先验             (归一化 + 距离加权)
        h_i' = W_self·h_i + ‖ₖ Σ_j α_ij^k · (Wₖ·h_j)     (各头聚合后拼接)
    距离先验 (近邻权重大) 作为乘性偏置注入, 让"地理上更近"的邻居天然更受关注。
    out_dim 在各头间均分, 保证总参数量与单头版本同量级(便于和基线公平对比)。
    """

    def __init__(self, in_dim: int, out_dim: int, heads: int = 4):
        super().__init__()
        assert out_dim % heads == 0, "out_dim 必须能被 heads 整除"
        self.heads = heads
        self.head_dim = out_dim // heads
        self.lin_self = nn.Linear(in_dim, out_dim)
        self.lin_neigh = nn.Linear(in_dim, out_dim)
        # 每个头独立的注意力打分向量 (用 [H, head_dim] 参数实现并行打分)
        self.attn_src = nn.Parameter(torch.empty(heads, self.head_dim))
        self.attn_dst = nn.Parameter(torch.empty(heads, self.head_dim))
        nn.init.xavier_uniform_(self.attn_src)
        nn.init.xavier_uniform_(self.attn_dst)
        self.leaky = nn.LeakyReLU(0.2)

    def forward(self, h, edge_index, num_nodes, edge_weight=None):
        # h: [B, N, C]
        B = h.size(0)
        H, D = self.heads, self.head_dim
        src, dst = edge_index[0], edge_index[1]
        wh = self.lin_neigh(h).view(B, num_nodes, H, D)    # [B, N, H, D]
        wh_src = wh.index_select(1, src)                   # [B, E, H, D]
        wh_dst = wh.index_select(1, dst)                   # [B, E, H, D]
        # 各头注意力打分 e_ij^k = LeakyReLU(a_src·wh_src + a_dst·wh_dst)
        e = self.leaky(
            (wh_src * self.attn_src).sum(-1) + (wh_dst * self.attn_dst).sum(-1)
        )                                                  # [B, E, H]
        # 沿目标节点 dst 做 softmax (按头分别归一化), 减最大值保数值稳定
        e = e - e.max()
        alpha = torch.exp(e)                               # [B, E, H]
        if edge_weight is not None:
            alpha = alpha * edge_weight.view(1, -1, 1)     # 距离先验 (近邻权重大)
        # 按 dst 归一化 (每个头独立)
        denom = torch.zeros(B, num_nodes, H, device=h.device)
        idx_d = dst.view(1, -1, 1).expand(B, -1, H)
        denom = denom.scatter_add(1, idx_d, alpha) + 1e-9
        alpha = alpha / denom.index_select(1, dst)         # [B, E, H]
        # 加权聚合 (每个头), 再把各头拼回 out_dim
        msg = wh_src * alpha.unsqueeze(-1)                 # [B, E, H, D]
        agg = torch.zeros_like(wh)                         # [B, N, H, D]
        idx = dst.view(1, -1, 1, 1).expand(B, -1, H, D)
        agg = agg.scatter_add(1, idx, msg)                 # [B, N, H, D]
        agg = agg.reshape(B, num_nodes, H * D)             # [B, N, out]
        return self.lin_self(h) + agg


# ════════════════════════════════════════════════════════════════════════════
# 真·时空 GNN
# ════════════════════════════════════════════════════════════════════════════
class SpatioTemporalGNN(nn.Module):
    """时空 GNN: 空间(图卷积) + 时间(GRU)。

    前向:
      x: [B, window, N, F]  +  static: [N, S]  +  embedding: [N, D] (可选)
        │
        ├─ 每个时刻: 拼接 [动态特征 ⊕ 静态属性 ⊕ embedding] -> 图卷积×L -> [B, window, N, H]
        │            (相邻站在这一步互相影响)
        ├─ 时间维: 对每个站, 把 window 个时刻的图表示喂给 GRU -> [B, N, H]
        └─ 预测头: -> [B, N]  每个站下一时刻占用
    """

    def __init__(
        self,
        dyn_dim: int,
        static_dim: int,
        embed_dim: int,
        hidden: int = 64,
        gnn_layers: int = 2,
        gru_layers: int = 2,
        dropout: float = 0.1,
        horizon: int = 1,
        gnn_type: str = "gat",
        heads: int = 4,
        delta_mode: bool = True,
    ):
        super().__init__()
        self.embed_dim = embed_dim
        self.horizon = horizon
        self.delta_mode = delta_mode  # True: 预测"相对当前的变化量Δ", 破除"输出水平线"惯性
        in_dim = dyn_dim + static_dim + embed_dim
        self.input_proj = nn.Linear(in_dim, hidden)
        if gnn_type == "gat":
            self.gnn = nn.ModuleList([GraphAttention(hidden, hidden, heads=heads) for _ in range(gnn_layers)])
        else:
            self.gnn = nn.ModuleList([GraphConv(hidden, hidden) for _ in range(gnn_layers)])
        self.gnn_norms = nn.ModuleList([nn.LayerNorm(hidden) for _ in range(gnn_layers)])
        self.act = nn.ReLU()
        self.dropout = nn.Dropout(dropout)
        self.gru = nn.GRU(hidden, hidden, num_layers=gru_layers, batch_first=True,
                          dropout=dropout if gru_layers > 1 else 0.0)
        # 多步预测头: 一次输出 horizon 个时刻
        self.head = nn.Sequential(
            nn.LayerNorm(hidden), nn.Linear(hidden, hidden // 2), nn.ReLU(),
            nn.Dropout(dropout), nn.Linear(hidden // 2, horizon),
        )

    def forward(self, x, static, edge_index, embedding=None, edge_weight=None):
        B, W, N, F = x.shape
        # 拼接静态属性 (广播到每个时刻) 和 embedding
        static_exp = static.view(1, 1, N, -1).expand(B, W, N, -1)
        parts = [x, static_exp]
        if embedding is not None and self.embed_dim > 0:
            emb_exp = embedding.view(1, 1, N, -1).expand(B, W, N, -1)
            parts.append(emb_exp)
        h = torch.cat(parts, dim=-1)              # [B, W, N, in_dim]
        h = self.input_proj(h)                    # [B, W, N, hidden]

        # ── 空间: 每个时刻做图卷积/图注意力 (把 B*W 压平成大批) ──
        # 残差连接: 图层输出 + 原始投影特征, 保留节点自身的强自相关信号,
        # 避免邻居聚合过度平滑 (这是 GNN 在强自相关任务上欠拟合的常见原因)。
        h = h.reshape(B * W, N, -1)
        for layer, norm in zip(self.gnn, self.gnn_norms):
            residual = h
            h = layer(h, edge_index, N, edge_weight)
            h = self.dropout(self.act(norm(h)))
            h = h + residual                      # 残差
        h = h.reshape(B, W, N, -1)                # [B, W, N, hidden]

        # ── 时间: 每个站独立过 GRU (把 N 并入 batch) ──
        h = h.permute(0, 2, 1, 3).reshape(B * N, W, -1)  # [B*N, W, hidden]
        out, _ = self.gru(h)
        last = out[:, -1, :]                      # [B*N, hidden]
        pred = self.head(last).view(B, N, self.horizon)  # [B, N, horizon]
        if self.delta_mode:
            # 残差预测: 输出 = 当前占用(基线) + 学到的变化量Δ。
            # x[:, -1, :, 0] 是最后一个历史时刻的 occupancy_norm, 作为每一步的基线广播。
            base = x[:, -1, :, 0].unsqueeze(-1)   # [B, N, 1]
            pred = base + pred
        return pred


# ════════════════════════════════════════════════════════════════════════════
# LSTM 基线 (无图, 每个站独立时序)
# ════════════════════════════════════════════════════════════════════════════
class LSTMBaseline(nn.Module):
    """基线: 每个站当作独立时间序列, 完全无视站间关系。

    输入输出与 STGNN 完全一致, 唯一差别是没有图卷积 -> 用来证明图结构的增益。
    """

    def __init__(self, dyn_dim, static_dim, embed_dim, hidden=64, num_layers=2, dropout=0.1, horizon=1, delta_mode=True):
        super().__init__()
        self.embed_dim = embed_dim
        self.horizon = horizon
        self.delta_mode = delta_mode
        in_dim = dyn_dim + static_dim + embed_dim
        self.input_proj = nn.Linear(in_dim, hidden)
        self.lstm = nn.LSTM(hidden, hidden, num_layers=num_layers, batch_first=True,
                            dropout=dropout if num_layers > 1 else 0.0)
        # 多步预测头: 一次输出 horizon 个时刻
        self.head = nn.Sequential(
            nn.LayerNorm(hidden), nn.Linear(hidden, hidden // 2), nn.ReLU(),
            nn.Dropout(dropout), nn.Linear(hidden // 2, horizon),
        )

    def forward(self, x, static, edge_index=None, embedding=None, edge_weight=None):
        B, W, N, F = x.shape
        static_exp = static.view(1, 1, N, -1).expand(B, W, N, -1)
        parts = [x, static_exp]
        if embedding is not None and self.embed_dim > 0:
            emb_exp = embedding.view(1, 1, N, -1).expand(B, W, N, -1)
            parts.append(emb_exp)
        h = torch.cat(parts, dim=-1)
        h = self.input_proj(h)                    # [B, W, N, hidden]
        # 每个站独立时序 (edge_index 完全没用上)
        h = h.permute(0, 2, 1, 3).reshape(B * N, W, -1)
        out, _ = self.lstm(h)
        last = out[:, -1, :]
        pred = self.head(last).view(B, N, self.horizon)  # [B, N, horizon]
        if self.delta_mode:
            base = x[:, -1, :, 0].unsqueeze(-1)   # [B, N, 1] 当前占用基线
            pred = base + pred
        return pred
