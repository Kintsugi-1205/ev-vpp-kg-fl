# 建设任务三 — 实现思路总览

> 任务名称：基于碳效可信计算的个性化充电策略推送与跨市场收益共享引擎  
> 华理工主责：子任务一（碳效可信追溯）+ 子任务二（多模态个性化）  
> 分支：`forecast/v23-shortterm-ci`｜最后更新：2026-06-16

---

## 一、核心设计哲学

### 两个反直觉决策

**1. LLM 不计算数字**

建设任务三字面是"用 LLM 生成个性化充电策略"。天真实现让 LLM 端到端既算碳/费用又输出话术——结果数字不可审计、幻觉无法兜底。本方案反其道：

> 碳/费用/排名等"必须可复现"的量全部由确定性引擎产出；LLM 只被请到传统方案真正无法替代的三个位置。

**2. 学术轻量而非重型运维**

| 重型方案 | 本期落地的等价实现 | 理由 |
|---------|------------------|------|
| 多节点 Hyperledger Fabric | Merkle 链 + append-only 块账本 + Fabric 兼容锚定适配层（`trust/ledger/fabric_anchor.py`，暴露channel/chaincode/tx_id，本地可验；真实多节点网络为后续可选项） | 同等不可篡改证据，零运维 |
| 真链上 Solidity 合约 | 确定性 Python 合约状态机 + 账本锚定 | 语义等价，可单测可追溯 |
| zk-SNARK（circom/snarkjs） | Pedersen + 比特分解范围证明 | 真零知识，纯标准库，离线可跑 |
| 在线 RL（实时 SAC） | 离线 CEM 线性策略 + 轻量 SAC 兼容 actor + 确定性兜底 | 增强而非阻塞，可复现 |
| 跨主体 MPC 全套件 | Paillier 同态加密（`trust/he/`），加法聚合场景下与原方案同一技术 | 无需 MPC 框架部署复杂度 |

全部模块零外部重依赖（纯标准库 + numpy + pandas），Python 3.9 兼容，TDD 锁定。

---

## 二、三层架构

```
┌── 地基层（V4–V6，已工业化）─────────────────────────────────────────────┐
│  engine/        物理碳核算：Arrhenius/SOC/BMS/grid-loss + Monte Carlo    │
│  credit/        碳信用分级 + 附加性三测试 + 防双重计算                    │
│  trust/         InputManifest(溯源) + CalculationReceipt(审计) + verify  │
│  forecast/      24h 碳强度预测（LightGBM+XGB+CatBoost）                  │
└──────────────── ▲ 经 api/composition.py 组合根注入 ──────────────────────┘

┌── 可信存证层（Phase 23 新增）──────────────────────────────────────────────┐
│  trust/merkle.py           SHA-256 Merkle 树，O(log N) 证明               │
│  trust/ledger/             append-only JSONL 块账本 + 链上锚定              │
│  trust/zkp/                Pedersen 承诺 + 比特分解范围证明（green_ratio）  │
│  credit/contract/          确定性碳积分合约状态机                           │
│  credit/points/            积分账本 + 兑换目录 + 服务层                     │
└─────────────────────────────────────────────────────────────────────────────┘

┌── 产品层 recsys/（建设任务三主体）──────────────────────────────────────────┐
│  层1（确定性，无 GPU，覆盖 80%）                                            │
│    tariff.py     分时电价模型                                               │
│    station.py    充电站属性                                                 │
│    optimizer.py  多目标推荐（碳/费用/时间三权重）                            │
│    rl/           离线 RL 策略增强（CEM 线性策略，确定性兜底）                │
│                                                                             │
│  层2（LLM 增值，sglang + nanobot，覆盖 20% 高价值场景）                     │
│    serving/      mlx_lm.server（Qwen3-8B-4bit，port 38080）                │
│    agents/       nanobot gateway（port 18790）                              │
│    api/chat.py   POST /chat — LLM 增值层入口                               │
│    LLM 三个不可替代价值点：                                                  │
│      ① 多约束意图理解（时间/里程/场景联合推理）                              │
│      ② 跨域推理叙事（碳排/费用/天气编织成个性化故事）                        │
│      ③ 主动异常洞察（高碳预警/满桩预警/电量风险）                           │
│                                                                             │
│  个性化闭环（Phase 22）                                                      │
│    profile.py / profile_manager.py   SQLite 画像 + EMA 学习               │
│    feature_extractor.py              行为特征数字化                         │
│    segmenter.py / cold_start.py      用户分群 + 冷启动                     │
│    feedback*.py                      采集 → 归一聚合 → JSONL               │
│    strategy_adjuster.py             画像 → optimizer 权重                  │
│                                                                             │
│  nanobot EV 充电技能（本地 skill）                                          │
│    scripts/nanobot_ev_recommend.py  路线续航分析 + 充电站推荐               │
│    data_sources/charging_stations.py OCM API + seed 数据                  │
│    data_sources/station_routing.py  高德路线 + haversine 估算              │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## 三、子任务实现细节

### 子任务一：全链路碳效可信追溯

#### 1. 多源融合碳计量（已有，V4–V6）
- ElectricityMap API → MEE 省级排放因子 → NASA+K 因子三级 fallback
- 三视角输出：AEF-gen / AEF-con / MEF（g/kWh）
- Monte Carlo 1000 次不确定性量化，95% 置信区间

#### 2. 数据溯源（`trust/`）
```
InputManifest    每个数据源记录 {来源名, URL, 抓取时间, SHA-256 哈希}
CalculationReceipt  中间检查点快照，result_hash 锁定输出
python -m trust.verify --receipt <date>_receipt.json   独立重验
```

#### 3. 区块链存证（Phase 23A，`trust/ledger/`）
- **Merkle 树**（`trust/merkle.py`）：每批 receipt 打 Merkle 根，O(log N) 包含证明
- **块账本**（`trust/ledger/block_ledger.py`）：JSONL 格式，prev_hash 链式连接，append-only
- **锚定**（`trust/ledger/anchor.py`）：块哈希写入本地锚点文件，可扩展至公链时间戳
- 独立验证：`python -m trust.verify --chain <ledger.jsonl>`

#### 4. 零知识证明（Phase 23B，`trust/zkp/`）

证明"green_ratio 超过阈值 θ"而不泄露精确值：

```
pedersen.py      Pedersen 承诺 C = r·G + v·H（椭圆曲线，标准库实现）
range_proof.py   比特分解 OR-proof：证明 v ∈ [0, 2^n) 且 v ≥ θ
zk_assertion.py  Fiat-Shamir 启发式：将交互式 Σ-proof 转为非交互
```

替代原 HMAC-SHA256 玩具签名，是真零知识（完备性/可靠性/零知识性均满足）。

#### 5. 防双重计数（已有）
- 确定性唯一 credit_id（accounting_date + episode_id + SHA-256）
- append-only JSONL 注册表（`trust/credit_registry/`）

---

### 子任务二：多模态 EV 个性化充电策略

#### 1. 确定性推荐引擎（层1，Phase 21A）

```
输入: 用户 SOC / 目标 SOC / 时间窗口 / 位置
  ↓
tariff.py     → 分时电价曲线（峰/谷/平）
station.py    → 附近充电站属性（功率/可用性/距离）
optimizer.py  → 多目标评分（碳×α + 费用×β + 时间×γ）
  ↓
输出: 结构化 JSON 推荐 + receipt_id（可审计）
```

#### 2. RL 动态策略增强（Phase 23D，`recsys/rl/`）

```
charging_env.py   Gym 环境：状态=(SOC,碳强度,电价,时间)，动作=充电功率
rl_strategy.py    CEM 离线线性策略，覆盖 Q-table，确定性 optimizer 兜底
train_policy.py   离线训练：随机策略 vs RL 策略回报对比
policy.json       训练结果持久化
```

训练命令：`.sglang-env/bin/python -m recsys.rl.train_policy --iters 20`

#### 3. 用户画像与个性化闭环（Phase 22）

```
行为事件(JSONL) → feature_extractor → 数值化特征向量
                                       ↓
                              profile_manager (EMA学习)
                                       ↓
               SQLite 画像 → strategy_adjuster → optimizer 权重调整
                    ↑
              feedback_aggregator ← 用户反馈(采集/归一/监控)
```

- 冷启动：`cold_start.py` 按车型/时段给新用户合理初始值
- 分群：`segmenter.py` 将用户分为节能型/便捷型/经济型
- 话术适配：`dialogue_adapter.py` 根据分群调整 LLM 叙事风格

#### 4. LLM 增值层（层2，Phase 21B/C）

**硬约束：**
1. LLM 永远不计算数字，所有数字来自确定性 tool 结果
2. GroundingValidator：断言 LLM 输出里每个数字能在 tool 结果中找到

**运行栈：**
```
用户输入（文字/语音）
  ↓ ASR（Whisper，modal/）
nanobot gateway（port 18790）
  ↓ skill: ev-charging（~/.nanobot/workspace/skills/）
mlx_lm.server（Qwen3-8B-4bit，port 38080）
  ↓ exec tool → scripts/nanobot_ev_recommend.py
确定性推荐结果（JSON）
  ↓ LLM 叙事包装
用户输出（文字/TTS）
```

**EV 充电 skill 参数：**
```bash
scripts/nanobot_ev_recommend.py \
  --soc 40 --target-soc 90 \
  --from-loc "浦东机场" \   # 起点 → 续航分析
  --dest "虹桥机场" \       # 目的地 → 查附近充电站
  --hours 2                 # 停留时间 → 影响策略权重
```

#### 5. 碳积分经济体系（Phase 23C，`credit/`）

```
减排行为 → 碳积分合约(credit_contract.py) → 积分账本(points_ledger.py)
                                                      ↓
                                          兑换目录(redemption_catalog.py)
                                          [充电优惠/停车/购物]
                                                      ↓
                                          积分服务(points_service.py)
```

- 合约：确定性状态机，余额永不为负，append-only 账本
- 积分 ID：`{user}_{timestamp}_{SHA256[:8]}` 防双计

#### 6. 碳效仪表盘（Phase 23E）

- 文件：`out/dashboard/index.html`
- 零依赖，离线打开：`open out/dashboard/index.html`
- 展示：实时碳强度 / 推荐效果 / 积分激励 / 减排趋势

---

## 四、KPI 验收对应

| KPI | 目标 | 实现位置 |
|-----|------|---------|
| 碳足迹溯源完整度 | ≥ 98% | `trust/` InputManifest + Receipt + Merkle 块账本 |
| 碳效计算准确率 | ≥ 90% | 三视角 CEF + MC 1000 次量化 |
| 用户满意度 | ≥ 95% | 画像闭环 + 多约束意图理解 + 仪表盘 |
| 节约充电费用 | ≥ 15% | 分时电价模型 + RL 谷时调度 |
| 碳积分跨场景消费 | 有效覆盖 | `credit/points/` 全链路打通 |
| 隐私保护（加分） | — | `trust/zkp/` 真零知识范围证明 |

---

## 五、关键文件索引

```
api/composition.py          组合根：依赖注入总装
api/v5_core.py              V5 LCA 统一入口
recsys/optimizer.py         多目标推荐核心
recsys/rl/                  RL 策略引擎
recsys/serving/llm_client.py  mlx_lm 客户端
trust/merkle.py             Merkle 树
trust/ledger/               块账本
trust/zkp/                  零知识证明
credit/contract/            碳积分合约
credit/points/              积分账本与兑换
scripts/nanobot_ev_recommend.py  EV 充电 nanobot skill
data_sources/charging_stations.py  充电站数据（OCM + seed）
data_sources/station_routing.py    路线规划（高德 + 估算）
out/dashboard/index.html    碳效仪表盘（零依赖）
docs/task3-kpi-acceptance.md  KPI 验收映射 + 可复现命令
```

---

## 六、端到端验证

```bash
# 全链路集成测试（碳核算→上链→ZKP→积分→兑换→仪表盘）
.sglang-env/bin/python -m pytest tests/test_task3_e2e.py -v

# 区块链存证
.sglang-env/bin/python -m pytest tests/test_merkle.py tests/test_block_ledger.py -q

# 零知识证明
.sglang-env/bin/python -m pytest tests/test_pedersen.py tests/test_range_proof.py -q

# 碳积分经济
.sglang-env/bin/python -m pytest tests/test_points_ledger.py tests/test_credit_contract.py -q

# RL 策略训练（回报对比）
.sglang-env/bin/python -m recsys.rl.train_policy --iters 20

# EV 充电推荐（手动测试）
.sglang-env/bin/python scripts/nanobot_ev_recommend.py \
  --soc 40 --target-soc 90 \
  --from-loc "浦东机场" --dest "虹桥机场" --hours 2

# 独立验证碳核算
.sglang-env/bin/python -m trust.verify --receipt trust/artifacts/<date>_receipt.json

# 碳效仪表盘
open out/dashboard/index.html
```
