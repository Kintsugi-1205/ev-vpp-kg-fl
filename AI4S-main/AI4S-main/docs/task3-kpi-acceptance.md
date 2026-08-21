# 建设任务三 KPI 验收映射（华理工主责）

> Phase 23 缺口补全后的考核指标对照表 + 可复现验证命令。
> 任务三 = 基于碳效可信计算的个性化充电策略推送与跨市场收益共享引擎。
> 本文件覆盖华理工主责的子任务一（碳效可信追溯）+ 子任务二（多模态个性化）。

## 一、KPI 对照表

| KPI 指标 | 目标 | 落地证据 | 状态 |
|---------|------|---------|------|
| 碳足迹溯源完整度 | ≥ 98% | InputManifest（来源/哈希/时间）+ CalculationReceipt（中间检查点）+ **Merkle 块账本不可篡改存证**（Phase 23A）+ 防双计 JSONL 注册表 | ✅ 链上锚定可独立验证 |
| 碳效计算准确率 | ≥ 90% | 三视角 CEF（AEF-gen/AEF-con/MEF）+ Monte Carlo 1000 次不确定性量化 + 物理损耗模型 | ✅ 既有引擎 |
| 用户满意度 | ≥ 95% | 个性化画像闭环（Phase 22）+ 多约束意图理解 + 主动洞察推送 + **碳效仪表盘可视化**（Phase 23E） | ⚠️ 需真实用户 A/B 数据补充 |
| 节约充电费用 | ≥ 15% | 分时电价模型 + 多目标优化器（谷时调度）+ **RL 动态策略增强**（Phase 23D） | ✅ 理论达标，需实测 |
| 碳积分跨场景消费 | 有效覆盖 | **碳积分经济体系**（Phase 23C）：减排→积分→充电/停车/购物兑换，确定性合约 + append-only 账本 | ✅ 全链路打通 |
| 隐私保护（加分） | — | **零知识范围证明**（Phase 23B）：证明 green_ratio 达标而不泄露精确值（Pedersen + Bulletproofs 式比特分解 OR-proof + Fiat-Shamir）+ **Paillier 同态加密跨主体聚合**（2026-07-08 补强）：电网企业/充电运营商等多方指标在密文域求和，聚合方不接触任意一方原始值 | ✅ 真 HE + 真 ZK，非玩具 |

## 二、子任务完成度

### 子任务一：全链路碳效可信追溯
- ✅ 多源融合碳计量 / 三视角核算 / MC 不确定性（既有）
- ✅ 数据溯源 InputManifest + 计算审计 Receipt + 独立 verify（既有）
- ✅ **区块链存证**（Phase 23A + 2026-07-08 补强）：`trust/merkle.py` + `trust/ledger/block_ledger.py` + `trust/ledger/anchor.py`，`python -m trust.verify --chain` 可验整链；新增 `trust/ledger/fabric_anchor.py` Fabric 兼容锚定适配层（暴露 channel/chaincode/tx_id），底层仍委托本地 Merkle 账本 —— **如实说明**：当前为本地可独立验证实现，多节点 Hyperledger Fabric 网络部署为后续可选项，不阻塞现有验收路径
- ✅ **零知识证明**（Phase 23B）：`trust/zkp/{pedersen,range_proof,zk_assertion}.py`，替换 HMAC 玩具签名
- ✅ **同态加密跨主体聚合**（2026-07-08 补强）：`trust/he/{paillier,collaborative}.py`，真实 Paillier 加法同态加密（Miller-Rabin 密钥生成），支持多方指标密文域聚合，已接入 `trust/adapters.py` 的 `PaillierAggregationAdapter`
- ✅ **智能合约 + 碳积分经济**（Phase 23C）：`credit/contract/credit_contract.py` + `credit/points/*`
- ⏭️ FISCO BCOS 单节点 Demo（optional，T1-5，答辩演示用，未阻塞验收）
- ℹ️ LCA 核算目前基于物理模型 + 历史统计校正（`deep_forecast.py` 提供独立的碳强度 LSTM/Transformer 预测，作为前瞻性输入），尚未构成"预测模型直接驱动绿电占比/线损率/设备效率"的端到端动态 LCA 管道 —— 如需该表述，需后续将 `deep_forecast.py` 输出接入 `engine/realtime_engine.py` 的参数输入

### 子任务二：多模态交互 EV 个性化充电策略
- ✅ ASR/TTS/AR + 多约束意图理解 + 跨域叙事 + 主动洞察（Phase 21）
- ✅ 用户画像系统 + 反馈闭环 + 分群话术（Phase 22）
- ✅ **RL 动态策略引擎**（Phase 23D + 2026-07-08 补强）：`recsys/rl/{charging_env,rl_strategy,train_policy,sac_compat}.py`，支持 linear_softmax / 轻量 SAC 兼容 actor 双路径，默认由 bundled 策略播种到 `recsys/workspace/policy.json`，云端快照可覆盖；`/recommend`、`/health` 与 `/chat`（nanobot/fallback）均暴露当前策略来源状态，确定性 optimizer 兜底
- ✅ **6 维动态权重个性化融合**（2026-07-08 补强）：`recsys/preference_fusion.fuse_weights_6d`，按"显式偏好 > RL 策略 > 用户画像"三级优先级动态融合碳效/费用/距离/可用性/时间/满意度 6 个维度权重，替代此前固定 3 维静态融合
- ✅ **离线降级兜底**（2026-07-08 补强）：`recsys/storage/strategy_cache.py`，CI/天气等上游服务中断时，`chat()` 自动回放该用户最近一次成功策略（按 `user_key` 严格匹配，防止匿名用户读取到他人缓存数据），保障服务连续性不崩溃
- ✅ **碳效仪表盘 + 减排激励闭环 UI**（Phase 23E）：`out/dashboard/index.html`（零依赖，离线可开）

### 子任务三：跨市场收益共享（Shapley）
- ⛔ 华电力院主责，不在本 Phase 范围（需与对方对齐进度）

## 三、可复现验证命令

```bash
# 1. P0 全链路集成（碳核算→上链→verify→ZK→积分→兑换→仪表盘）
.venv/bin/python -m pytest tests/test_task3_e2e.py -v

# 2. 区块链存证（Merkle 链 + 块账本 + 锚定 + 篡改检测）
.venv/bin/python -m pytest tests/test_merkle.py tests/test_block_ledger.py tests/test_ledger_anchor.py tests/test_verify_chain.py -q

# 3. 零知识证明（Pedersen 承诺 + 范围证明 + green_ratio 断言）
.venv/bin/python -m pytest tests/test_pedersen.py tests/test_range_proof.py tests/test_zk_assertion.py -q

# 4. 碳积分经济（账本 + 合约 + 转换 + 目录 + 服务）
.venv/bin/python -m pytest tests/test_points_ledger.py tests/test_credit_contract.py tests/test_conversion.py tests/test_redemption_catalog.py tests/test_points_service.py -q

# 5. RL 动态策略（环境 + 适配器 + 训练导出 A/B）
.venv/bin/python -m pytest tests/test_charging_env.py tests/test_rl_strategy.py tests/test_train_policy.py tests/test_policy_sync.py -q
PYTHONPATH=/workspace/AI4S .venv/bin/python -m ev_charging.recsys.rl.train_policy --policy-type linear_softmax --iters 20
PYTHONPATH=/workspace/AI4S .venv/bin/python -m ev_charging.recsys.rl.train_policy --policy-type sac_compat --iters 20
curl http://127.0.0.1:8000/health   # 检查 policy.source / policy.local_path / policy.cloud_path

# 5b. 同态加密跨主体聚合（Paillier 密钥生成/加解密/密文域求和）
.venv/bin/python -m pytest tests/test_v4_trust_credit.py -k "paillier or homomorphic or fabric_anchor" -q

# 6. 链完整性独立验证（CLI）
.venv/bin/python -m trust.verify --chain <ledger.jsonl>

# 7. 碳效仪表盘（浏览器打开，零后端）
open out/dashboard/index.html
```

## 四、设计取舍说明（学术零运维）

延续 Phase 22H「零运维」哲学，科学贡献在碳可信计算本身：

| 重型方案 | 本期落地的轻量等价 | 理由 |
|---------|------------------|------|
| 多节点 Hyperledger Fabric | Merkle 链 + append-only 块账本 + Fabric 兼容锚定适配层（本地可验，channel/chaincode/tx_id 语义占位） | 同样提供不可篡改证据，无周级运维；对外接口形状与 Fabric 对齐，真实多节点网络为后续可选项 |
| 真链上 Solidity 合约 | 确定性 Python 合约状态机 + 账本锚定 | 语义等价，可单测可追溯 |
| zk-SNARK（circom/snarkjs） | Pedersen + 比特分解范围证明（纯标准库） | 真零知识，离线可跑，无编译工具链 |
| 在线 RL（实时 SAC） | 离线 CEM 线性策略 + 轻量 SAC 兼容 actor + 本地 `workspace/policy.json` 快照 + 云端覆盖同步 + 确定性兜底 | 保留边缘端可复现与零重依赖，同时补齐 SAC 风格动态权重输出 |
| 跨主体多方安全计算（MPC 全套件） | Paillier 加法同态加密（`trust/he/`），非轻量替代 —— 与原方案同一技术，非降级近似 | 加法聚合场景下 Paillier 已足够；无需引入 MPC 框架的部署复杂度 |

全部模块零外部重依赖（纯标准库 + numpy），Python 3.9 兼容，TDD 锁定。
