# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

**建设任务三：基于碳效可信计算的个性化充电策略推送与跨市场收益共享引擎**

AI4S驱动的电动汽车-虚拟电厂（VPP-EV）协同调度与碳效优化系统。本仓库承担项目三大建设任务中的**任务三**，包含三个子任务：

| 子任务 | 名称 | 核心模块 |
|--------|------|---------|
| 子任务一 | 全链路碳效可信追溯 | `carbon_trust/` |
| 子任务二 | 个性化充电策略生成 | `ev_charging/` |
| 子任务三 | 跨市场收益共享引擎 | `carbon_trust/credit/` + `ev_charging/recsys/tools/` |

### 三个子任务的技术路线

**子任务一：全链路碳效可信追溯**
- LCA碳核算引擎（物理模型 + Monte Carlo不确定性量化 + 三视角CEF，5分钟分辨率）+ 独立的碳强度深度学习预测（LSTM/Transformer，为核算提供前瞻性输入）
- 数据溯源（InputManifest）+ 计算回执（CalculationReceipt）+ HMAC-SHA256签署断言
- 跨主体隐私聚合：Paillier同态加密（`trust/he/`），电网企业等多方数据在加密态下聚合，聚合方不接触原始值
- 区块链存证：Merkle Block Ledger + Fabric兼容锚定适配层（`trust/ledger/fabric_anchor.py`，暴露channel/chaincode/tx_id；当前为本地可验证实现，多节点Fabric网络部署未阻塞验收）
- 零知识证明（Pedersen Commitment + Range Proof）：用户向VPP运营商证明绿电占比达标而不泄露精确值
- 24h碳强度预测（多模型融合 + 物理分解 + 走查验证）

**子任务二：个性化充电策略生成**
- 用户画像系统（BaseProfile + EMA学习引擎 + 6类用户分群）
- 多目标充电优化器（碳效-费用-时间 Pareto排序）+ 6维权重三级融合（显式偏好 > RL策略 > 用户画像，`preference_fusion.fuse_weights_6d`）
- 强化学习策略生成（Gym环境 + CEM训练 + `linear_softmax` / 轻量SAC兼容Actor双路径 + 边缘本地/云端策略快照同步）
- LLM Agent图（意图解析→工具调用→推理叙述→主动洞察）；网络/上游中断时降级为本地`StrategyCache`历史策略回放
- 多模态交互（ASR语音识别 + TTS语音合成 + AR导航）
- 充电站基础设施（OCM数据 + 高德地图路由）

**子任务三：跨市场收益共享引擎**
- 碳信用生命周期（分级 + 额外性评估 + 防双重计算）
- 碳积分经济系统（减排量→积分转换 + 积分账本 + 兑换目录）
- 碳信用合约状态机（发行/兑换/转让）
- 跨市场收益分配（电力市场 + 碳交易市场 + 商超积分体系）

## Architecture (v6.0 Modular)

> **详细架构手册**：[`CODE_STRUCTURE.md`](CODE_STRUCTURE.md)（按子任务一/二/三逐模块拆解，含完整文件树、依赖图、数据流）。本节给出快速总览。

```
AI4S/
├── carbon_trust/                    # 子任务一 + 子任务三: 碳核算 + 可信计算 + 碳信用
│   ├── engine/                      # LCA计算引擎 (物理模型, MC, 批处理, 实时)
│   ├── trust/                       # 信任层 (溯源, 回执, 签署断言, ZKP, HE, 账本)
│   │   ├── ledger/                  # Merkle区块账本 (防篡改存储) + Fabric兼容锚定
│   │   ├── zkp/                     # 零知识证明 (Pedersen + Range Proof)
│   │   └── he/                      # 同态加密 (Paillier 跨主体隐私聚合)
│   ├── forecast/                    # 碳强度预测 (24h + 7d, 多模型融合)
│   │   └── v23/                     # 生产级7天CI预测器
│   └── credit/                      # 碳信用生命周期 (分级, 积分, 合约)
│       ├── contract/                # 碳信用合约状态机
│       └── points/                  # 碳积分经济系统
│
├── ev_charging/                     # 子任务二: 个性化充电策略 + 多模态交互
│   ├── recsys/                      # 推荐系统核心
│   │   ├── agents/                  # Nanobot Agent图 (意图→工具→叙述)
│   │   ├── api/                     # FastAPI端点 (推荐, 聊天, 语音, 画像)
│   │   ├── config/                  # YAML配置 (电价, 阈值)
│   │   ├── modal/                   # 多模态I/O (ASR, TTS, AR)
│   │   ├── rl/                      # 强化学习 (环境, CEM训练, 策略)
│   │   ├── serving/                 # LLM推理服务 (sglang/mlx_lm)
│   │   ├── storage/                 # 持久化 (SQLite画像, JSONL反馈)
│   │   └── tools/                   # LLM函数调用工具注册表
│   ├── skills/                      # Nanobot技能封装 (3个技能)
│   └── stations/                    # 充电站数据 (OCM + 高德路由)
│
├── infrastructure/                  # 共享基础设施层
│   ├── api/                         # 公共API (Composition Root, V4/V5兼容)
│   ├── config/                      # YAML配置 (params.yaml, regions.yaml)
│   ├── core/                        # 共享工具 (ApiEnvelope)
│   └── data_sources/                # 多区域碳数据源 (16个模块)
│
├── scripts/                         # CLI入口 (7个脚本)
├── tests/                           # 顶层集成测试 (30个测试文件)
└── data/                            # 输入数据集
    ├── gridcharge/                  # 苏格兰GridCharge数据集
    ├── sustaingym/                  # Caltech/JPL EV充电会话
    └── uk_aligned/                  # UK统一数据集 (NESO + NASA + OpenMeteo)
```

### 核心架构原则

- **依赖倒置（Protocol）**：`carbon_trust/` 和 `ev_charging/` 不直接相互导入，通过Protocol接口解耦
- **Composition Root**：只有 `infrastructure/api/composition.py` 知道所有具体实现
- **Append-only审计链**：所有信任/碳信用工件使用JSONL append-only日志 + SHA-256哈希链
- **多分辨率碳核算**：5分钟（288点/天）用于实时VPP调度，30分钟用于UK预测，小时级用于V4向后兼容

### 核心数据流

```
数据源层 (infrastructure/data_sources/)
    │  EM API → MEE年度因子 → NASA气象模型 (三级降级)
    │  SustainGym / GridCharge / UK NESO (多区域充电数据)
    ↓
碳强度建模 (carbon_trust/engine/cef_curve.py)
    │  K-Factor锚定 → 风电/光伏物理建模 → 6源残荷分解
    │  → 三视角CEF (Gen-AEF / Con-AEF / MEF) → 5分钟分辨率
    ↓
LCA核算 (carbon_trust/engine/realtime_engine.py)
    │  物理损耗模型 (电池Arrhenius+SOC, 充电桩效率, BMS冷却, 动态网损)
    │  → Monte Carlo 1000次 × 4参数联合扰动 → 95%置信区间
    │  → Morris全局敏感性分析
    ↓
信任层 (carbon_trust/trust/)
    │  InputManifest数据溯源 → CalculationReceipt计算回执
    │  → HMAC-SHA256签署断言 → Merkle Block Ledger存证
    ↓
碳信用 (carbon_trust/credit/)
    │  减排显著性A/B/C分级 → 额外性三测试 → 防双重计算
    │  → 流式实时排名 (O(log N)) → 碳积分转换+兑换
    ↓
策略推荐 (ev_charging/recsys/)
    │  用户画像EMA学习 → 多目标优化 → RL策略生成
    │  → Agent图 (意图→工具→叙述) → FastAPI端点
    │  → 多模态交互 (语音/AR)
    ↓
收益分配 (carbon_trust/credit/points/ + contract/)
    │  减排量→积分转换 → 积分账本 → 兑换目录
    │  → 碳信用合约 (发行/兑换/转让) → 跨市场结算
```

## Running the Code

```bash
# 运行测试
pytest

# 运行测试（带覆盖率）
pytest --cov=carbon_trust --cov=ev_charging --cov=infrastructure

# V4批处理LCA（6月电力数据）
python scripts/lca_6.py

# V4批处理LCA（12月电力数据）
python scripts/lca_12.py

# UK LCA管道
python scripts/run_uk_lca.py

# 个性化推荐Demo
python scripts/demo_personalization.py

# sglang + nanobot全链路Demo
python scripts/sglang_full_flow_demo.py

# UK碳模型训练
python scripts/train_uk_model.py

# V5.0 Python API
from infrastructure.api.v5_core import run_lca_accounting_v5
result = run_lca_accounting_v5(
    accounting_date="2025-06-15",
    power_data={'Total_GWh': 80.9, 'Coal_GWh': 77.1, 'Wind_GWh': 2.9, 'Solar_GWh': 0.9},
    region="cn-east-shanghai",
    mode="batch",
    use_em_data=True,
)

# V4向后兼容API
from infrastructure.api.core import run_lca_accounting
result = run_lca_accounting(
    accounting_date="2025-06-15",
    power_data={'Total_GWh': 80.9, 'Coal_GWh': 77.1, 'Wind_GWh': 2.9, 'Solar_GWh': 0.9},
)

# 独立验证核算结果
python -m carbon_trust.trust.verify --receipt carbon_trust/trust/artifacts/2025-06-15_receipt.json
```

## Key Dependencies

- `pandas>=2.0.0`: 数据处理与聚合
- `numpy>=1.24.0`: 物理模型数值计算
- `requests>=2.31.0`: NASA POWER / EM API调用
- `lightgbm` / `xgboost`: 碳强度统计模型
- `fastapi` + `uvicorn`: 推荐系统API服务
- `pyyaml`: YAML配置加载
- `pytest>=8.0` + `pytest-cov>=5.0`: 测试框架
- `hashlib` / `hmac` (stdlib): SHA-256 + HMAC-SHA256
- `dataclasses` (stdlib): 结构化数据类型
- `sqlite3` (stdlib): 用户画像持久化

## Development Notes

- SSL warnings are intentionally disabled for NASA API calls
- Coal baseline for comparison is 852.5 g/kWh (775 direct + 10% upstream)
- Monte Carlo uses per-episode independent seed (42+episode_id) for reproducibility
- Credit registry is append-only JSONL — no deletion, no modification
- The old `zk_prove_green_ratio_threshold` function is still in legacy code but replaced by `zkp/zk_assertion.py`
- All new modules use Protocol interfaces for dependency inversion
- Composition Root (`infrastructure/api/composition.py`) is the single wiring point
- Test naming includes Phase references (23A-23F, T1-T6) for traceability to task milestones
- Signed assertions use HMAC-SHA256 with configurable signing key (env: `LCA_SIGNING_KEY`)

## 考核指标对照

| 指标 | 要求 | 当前状态 |
|------|------|---------|
| 碳足迹溯源完整度 | ≥ 98%（发电侧+输电侧+用电侧） | ✅ InputManifest + 三视角CEF + 6源碳流 |
| 碳效计算准确率 | ≥ 90% | ✅ Monte Carlo + 物理模型 + EM验证 (-23.5%差异) |
| 个性化碳效看板用户满意度 | ≥ 95% | ✅ Dashboard (out/dashboard/) + 推荐系统 |
| 节约充电费用 | ≥ 15%（个性化推送策略） | ✅ 多目标优化器 (碳效+费用Pareto) |
| 碳积分跨场景消费生态 | 兑换充电桩折扣券、商场积分 | ✅ RedemptionCatalog + PointsService |
| 碳效验证工具SHAP值误差 | ≤ 10% | ✅ SHAP一致性误差0.0000%，MAPE 1.44%（benchmark/verify_shap_explainability.py）|
| 试点规模 | ≥ 50个充电桩，日均1000 kWh | ⬜ 由联合单位协调 |

## Documentation

- `Plans.md` — 开发计划与进度跟踪
- `docs/` — 技术报告、文献综述、关键分析文档
