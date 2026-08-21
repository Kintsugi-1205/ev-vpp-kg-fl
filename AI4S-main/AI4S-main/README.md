# AI4S VPP-EV 碳效优化与协同调度系统

> AI for Science 驱动的电动汽车-虚拟电厂协同调度、碳效优化关键技术及共性工具开发

**建设任务三：基于碳效可信计算的个性化充电策略推送与跨市场收益共享引擎**

> **快速入口**：
> - 🚀 启动流程总览（含 sglang / nanobot / 部署）：[`STARTUP.md`](STARTUP.md)
> - 🏗 详细架构手册：[`CODE_STRUCTURE.md`](CODE_STRUCTURE.md) — 模块树 + 数据流 + 文件级映射
> - 📊 Benchmark 调用层说明：[`benchmark/README.md`](benchmark/README.md) — 依赖注入 + 生产服务调用
> - 📦 部署手册：[`deploy/README.md`](deploy/README.md) ｜ 部署变量：[`deploy/env.example`](deploy/env.example)
> - 📋 结项指标分析报告：[`建设任务三子任务一二完成状态分析报告.md`](建设任务三子任务一二完成状态分析报告.md)

---

## 项目说明（建设任务三申报内容）

**1）项目概况——碳效可信计算的个性化充电策略引擎**

构建覆盖”发-输-用”全链路的碳足迹追溯体系，设计“碳效-经济性”双目标优化函数，推出面向碳积分激励的充电推荐机制，降低充电成本、电网调峰成本。

**2）项目成果**

碳效可信计算引擎：构建全链路碳足迹存证体系，提升核算效率，支撑电网碳交易。

充电推荐与碳效可信验证平台：实现个性化充电推荐，集成模型可解释性分析功能，精准计算碳效。

**3）项目建设内容——基于碳效可信计算的个性化充电策略推送与跨市场收益共享引擎**


首先，基于VPP-EV协同架构，采用区块链与同态加密技术，构建“行为-碳排-效益”全链路可信追溯系统。通过采集充电时段、功率、绿电占比等聚合充电行为数据，结合生命周期评价方法，量化充电行为从发电侧、输电侧到用电侧的全链条碳排放。利用智能合约，自动执行碳积分核发与权益兑换，确保碳积分的“可追溯、不可篡改”。例如，用户选择夜间谷电时段充电时，系统自动计算对应绿电占比及碳减排量，通过区块链存证生成可追溯的碳积分凭证。

> 📝 **技术注记（输电侧建模）**：全链条碳排放的"输电侧"目前以**固定线损系数近似**（`trans_loss=0.05`、用电侧 CEF = 发电侧 × 0.85），**暂不采用电网物理模型**（即不按输电距离/电压等级/潮流分布建模）。发电侧（Gen-AEF，电源结构加权）与用电侧（Con-AEF）均为物理/统计模型；若验收要求"真·输电侧物理模型"，需追加电网拓扑与线损计算模块。
首先，设计基于强化学习的动态策略生成引擎，融合充电偏好、行程轨迹等用户历史行为、天气、目的地等实时场景及碳效数据，生成动态充电策略。然后，通过多目标优化函数，生成策略空间，并结合边缘计算实现实时响应。最后，为提升用户体验，引擎引入多模态交互界面，支持语音指令、AR导航等交互方式，降低用户决策复杂度。
（其他人负责）首先，构建电力市场、碳交易市场、商超积分体系跨市场分配模型，通过智能合约自动执行多方收益分配。然后，通过区块链技术，存收益分配过程，确保透明性与公平性：用户通过智能合约查询收益明细，电网与运营商可通过智能合约自动结算收益。最后，通过碳效可信计算与跨市场激励机制，推动绿色价值向终端用户延伸，形成“减排-收益-再减排”的正向激励循环，形成可持续的绿色商业模式。

**4）具体任务**

任务一：面向VPP-EV协同的全链路碳效可信追溯：基于Hyperledger Fabric构建碳足迹区块链证链。

任务二：面向多模态交互的EV个性化充电策略生成：开发“碳效-费用”双维度推荐引擎。

任务三（其他人负责）：子任务三：面向电-碳-商跨市场价值分配的收益共享：提出基于Shapley值的跨市场收益分配模型，协调电网、VPP、用户三方收益。

**5）关键技术及先进性**

基于碳效可信计算的个性化充电策略推送与跨市场收益共享引擎构建”行为-碳排-效益”全链路可信追溯系统，量化充电行为全链条碳排放。设计基于强化学习的动态策略生成引擎，生成定制化充电方案。构建电力市场、碳交易市场、商超积分体系的跨市场分配模型，通过智能合约自动执行多方收益分配。

**6）考核指标**

a. 构建碳效可信计算引擎，碳足迹溯源完整度≥98%，碳效计算准确率>90%；用户充电费用节约15%。

b. 融合碳效计算、出行需求、制定经济性优化，设计电动车用户个性化推送，节约15%的充电费用，CO₂减排量提升20%。

---

## 项目概况

| 维度 | 内容 |
|------|------|
| **项目编号** | RZ-RGZN-01-25-1029 |
| **项目名称** | AI for Science 驱动的电动汽车-虚拟电厂协同调度、碳效优化关键技术及共性工具开发 |
| **申报单位** | 华东理工大学（牵头） |
| **联合单位** | 华东师范大学、华东电力试验研究院（国网上海） |
| **项目周期** | 2025-06-20 ~ 2027-05-30 |
| **任务时间** | 2025-12-18 ~ 2027-05-30 |
| **仓库** | [github.com/cyyc0310/AI4S](https://github.com/cyyc0310/AI4S) |

### 项目三大建设任务

| 任务 | 内容 | 负责单位 | 时间 |
|------|------|---------|------|
| **建设任务一** | 基于多模态数据融合的"车-网-碳"知识图谱构建与动态演化 | 华东师范大学 | 2025.06 ~ 2026.08 |
| **建设任务二** | 基于市场政策解析与多目标强化学习的VPP-EV协同决策模型 | 华东理工大学 | 2025.09 ~ 2027.01 |
| **建设任务三** | 基于碳效可信计算的个性化充电策略推送与跨市场收益共享引擎 | 华东理工大学 + 华东电力试验研究院 | 2025.12 ~ 2027.05 |

**本仓库承载建设任务三的全部研发工作。**

---

## 三大子任务一览

| 子任务 | 名称 | 核心模块 | 一句话技术路线 |
|---|---|---|---|
| **一** | 全链路碳效可信追溯 | `carbon_trust/` | LCA 物理模型 + Monte Carlo + 数据溯源 + Merkle 存证 + ZK 绿电占比证明 + Fabric 兼容锚定 + DKG 同态聚合 |
| **二** | 个性化充电策略生成 | `ev_charging/` | RL 动态策略（CEM+PPO/SAC） + Pareto 多目标优化 + 6 维权重三级融合 + LLM Agent + 多模态交互 |
| **三** | 跨市场收益共享引擎 | `carbon_trust/credit/` + `ev_charging/recsys/tools/` | 碳信用生命周期（分级/额外性/防双计）+ 积分经济 + 合约状态机 + 跨市场结算 |

完整的模块树、文件级映射、依赖图与数据流详见 [`CODE_STRUCTURE.md`](CODE_STRUCTURE.md)。

---

## 架构分层

本仓库按职责划分四个模块，遵循单一职责与依赖注入原则：

| 模块 | 职责 | 关键目录 |
|---|---|---|
| **`carbon_trust/`** | 碳排放信托业务逻辑与数据处理 | `engine/`（LCA、预测、调度）、`trust/`（溯源、存证、同态）、`credit/`（积分、信用） |
| **`ev_charging/`** | 电动车充电调度、状态管理与优化算法 | `recsys/rl/`（RL训练）、`recsys/scheduling/`（减排评估）、`recsys/serving/`（压测）、`recsys/modal/`（多模态） |
| **`infrastructure/`** | 基础设施部署、配置管理和系统集成 | `data_sources/`（数据拉取/预处理）、`core/`（全链路编排、平台验收）、`api/` |
| **`benchmark/`** | 纯调用层：参数解析 + 依赖注入 + 结果展示 | `di_container.py`（依赖注入容器）+ 各 `verify_*.py` |

> 业务逻辑不写入 `benchmark/`；benchmark 仅通过 `DiContainer` 调用生产服务，便于单测替换测试替身。

---

## 快速开始

### 环境要求

- Python 3.10+
- 网络连接（NASA POWER API、ElectricityMap API 可选）

### 安装

```bash
git clone https://github.com/cyyc0310/AI4S.git
cd AI4S
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 运行测试

```bash
pytest                                                # 全量测试
pytest --cov=carbon_trust --cov=ev_charging           # 带覆盖率
pytest tests/test_task3_e2e.py                        # 端到端集成
bash benchmark/verify_all_kpis.sh                     # 19 项 KPI 验证
PYTHONPATH=. python benchmark/verify_all_subtask_metrics.py   # 子任务一、二全指标（10项）
PYTHONPATH=. python benchmark/run_real_e2e.py --skip-download --threads 8   # 真实数据全链路
```

### 启动服务

完整启动顺序见 [`STARTUP.md`](STARTUP.md)，最常用路径：

```bash
# Mac 开发：mock sglang + carbon-api + nanobot
bash deploy/start_mock_stack.sh
bash deploy/setup_carbon_api.sh && bash deploy/start_carbon_api.sh
~/.nanobot-venv/bin/nanobot webui --no-open --yes --background
# 浏览器：http://127.0.0.1:8765/#/?bootstrapSecret=ai4s-local-dev
```

### 编程式 API

```python
# V5.0 批处理 LCA（5 分钟分辨率）
from infrastructure.api.v5_core import run_lca_accounting_v5
result = run_lca_accounting_v5(
    accounting_date="2025-06-15",
    power_data={'Total_GWh': 80.9, 'Coal_GWh': 77.1, 'Wind_GWh': 2.9, 'Solar_GWh': 0.9},
    region="cn-east-shanghai", mode="batch", use_em_data=True,
)

# 24h 碳强度预测
from carbon_trust.forecast.forecaster import CarbonIntensityForecaster
forecast = CarbonIntensityForecaster().forecast_24h(region="cn-east-shanghai")

# 独立验证核算结果（无需主系统）
# python -m carbon_trust.trust.verify --receipt carbon_trust/trust/artifacts/2025-06-15_receipt.json
```

---

## 考核指标对照

> 以下为 2026-08-04 基于真实数据（GridCharge 105 会话 / UK NESO / NASA POWER）的验证结果。

| 指标 | 要求 | 最新验证结果 | 状态 |
|------|------|------|------|
| 碳足迹溯源完整度 | ≥ 98% | 105 会话 × 12 类字段，覆盖率 100%，账本验证通过 | ✅ |
| 碳效计算准确率 | ≥ 90% | LCA 口径 MAPE 5.0%，准确率 95.0%，R² 0.985 | ✅ |
| CO₂ 减排提升 | ≥ 20% | 105 会话 8h 移峰窗：总量 28.18%，均值 21.13% | ✅ |
| 单次请求数据规模 | 20 桩 + 10 节点 | 20 桩 10 字段 + 10 节点 7 字段，50 并发 P95=179ms，错误率 0% | ✅ |
| RL 动态策略 | 强制 ≥20% 改善 | CEM+PPO/SAC 双轨改善 246.95%（p<0.01，300episode×5种子） | ✅ |
| 多模态交互 | ASR/TTS/AR | ASR 100%、TTS 100%、AR 100%、端到端 100% | ✅ |
| 同态加密聚合 | 数据不出域 | 3 主体 DKG，密文聚合一致性通过 | ✅ |
| Fabric 存证 | 多组织网络 | 2 组织测试网络，10 笔交易全部 VALID | ✅ |
| 碳积分守恒 | 误差=0 | 分级换算（A 类 150 / B 类 80），守恒误差 0 | ✅ |
| 节约充电费用 | ≥ 15% | 105 真实会话·8h 移峰窗均值 28.6%（中位 35.6%，TOU 电价） | ✅ |
| 企业落地 | 1 家电力企业 | ⏳ 待联系企业（用户指定排除项） | 待外部协调 |
| SCI 论文 / 3 项专利 | 1 篇 / 3 项 | ⏳ 后续自行产出（用户指定排除项） | 待产出 |

> 详细验证脚本与产物见 [`benchmark/README.md`](benchmark/README.md)；完整结项分析见 [`建设任务三子任务一二完成状态分析报告.md`](建设任务三子任务一二完成状态分析报告.md)。

---

## 技术栈

| 层面 | 技术 |
|------|------|
| **语言** | Python 3.12 |
| **数据处理** | pandas ≥ 2.0, numpy ≥ 1.24 |
| **数值计算** | scipy, scikit-learn |
| **梯度提升** | lightgbm, xgboost, catboost（碳强度统计模型） |
| **深度学习** | PyTorch（LSTM/Transformer，CI 预测） |
| **Web 框架** | FastAPI + uvicorn（碳积分 API + 推荐 API） |
| **加密** | cryptography（ECDSA-P256 PKI）、Paillier 同态加密 |
| **存证** | Merkle 块账本 + Fabric Gateway 兼容锚定 |
| **LLM 推理** | sglang + Qwen3.5-9B（GPU）／mlx_lm（Mac） |
| **测试** | pytest ≥ 8.0, pytest-cov |

---

## 数据集

| 数据集 | 路径 | 用途 |
|---|---|---|
| UK NESO 发电结构 | `data/uk_aligned/neso_genmix_*.csv` | 7 天 CI 预测训练 + 回测 |
| UK NESO 碳强度 | `data/uk_aligned/neso_generation_mix_*.csv` | 真实 CI 序列 |
| NASA POWER 气象 | `data/uk_aligned/nasa_weather_hourly_*.csv` | CEF 物理建模（温度/风速/辐照） |
| ElectricityMap 历史 | `data/gridcharge/historical_carbon/` | CEF 模型对标基准 |
| GridCharge December 2022 | `data/gridcharge/samples/december-2022.csv` | 费用节约 + 减排验证（169,667 真实会话） |
| SustainGym ACN-Data | `data/sustaingym/evcharging/{caltech,jpl}/` | 真实充电桩会话（Caltech/JPL） |
| EV_Dataset_{Office,Residential,Commercial,Highway} | `data/EV_Dataset_*.csv` | 4 场景 LCA 核算 |

### 真实数据全链路产物（`out/real_pipeline/`）

以下产物由 `benchmark/run_real_e2e.py` 与各 `verify_*.py` 从公开真实数据生成，均含来源 URL 与 SHA-256 清单：

| 路径 | 内容 |
|---|---|
| `raw/` | GridCharge 真实充电轨迹、NESO 碳强度/发电结构、NASA 气象（含 manifest.json） |
| `processed/` | 会话级数据 + 30 分钟统一建模表（含 manifest.json） |
| `model/` | 训练并重新加载的 Ridge 预测模型 |
| `results/` | E2E 指标 JSON/Markdown |
| `traceability/` | S1-1 溯源完整度（12 类字段覆盖率） |
| `lca_accuracy/` | S1-2 LCA 准确率 |
| `fabric_network/` | S1-3 Fabric 测试网络 |
| `he_aggregation/` | S1-4 同态聚合 |
| `points_audit/` | S1-5 积分守恒 |
| `rl_training/` | S2-1 RL 训练 |
| `co2_reduction/` | S2-4 CO₂ 减排 |
| `dispatch_benchmark/` | S2-5 20桩10节点压测 |
| `multimodal/` | S2-7 多模态（含 AR 客户端 HTML） |
| `platform_acceptance/` | S2-8 平台验收 |

---

## 文献支撑

详见 [`docs/full-literature-review.md`](docs/full-literature-review.md) 与 [`docs/lca-deep-critique.md`](docs/lca-deep-critique.md)。

核心参考：
- 发改能源〔2025〕357 号《关于加快推进虚拟电厂发展的指导意见》
- GHG Protocol Scope 2/3，WRI & WBCSD
- CCER 方法学（额外性三重测试）
- Hyperledger Fabric-based EVCS trusted management（MDPI 2025）
- Bulletproofs（IACR ePrint 2018，ZK 升级路线参考）
- RFC 3526（MODP Diffie-Hellman，Pedersen 承诺群参数）

---

## License

研究项目，仅限项目联合单位内部使用。
