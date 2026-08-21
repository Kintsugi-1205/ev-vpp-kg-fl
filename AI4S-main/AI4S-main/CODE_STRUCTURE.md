# 建设任务三：代码结构与子任务映射文档

> 本文档将建设任务三的每个子任务模块与代码仓库的每个文件夹一一对应。

---

## 总览映射

```
建设任务三：基于碳效可信计算的个性化充电策略推送与跨市场收益共享引擎
│
├── 子任务一：全链路碳效可信追溯 ──────────── carbon_trust/
│   ├── 1.1 LCA碳核算引擎 ──────────────── carbon_trust/engine/
│   ├── 1.2 碳强度预测 ─────────────────── carbon_trust/forecast/
│   ├── 1.3 信任验证层 ─────────────────── carbon_trust/trust/
│   └── 1.4 碳信用管理（基础） ──────────── carbon_trust/credit/grading.py 等
│
├── 子任务二：个性化充电策略生成 ──────────── ev_charging/
│   ├── 2.1 用户画像与偏好学习 ─────────── ev_charging/recsys/profile*.py
│   ├── 2.2 多目标充电优化器 ───────────── ev_charging/recsys/optimizer.py
│   ├── 2.3 强化学习策略引擎 ───────────── ev_charging/recsys/rl/
│   ├── 2.4 LLM Agent图 ──────────────── ev_charging/recsys/agents/
│   ├── 2.5 多模态交互 ────────────────── ev_charging/recsys/modal/
│   ├── 2.6 充电站基础设施 ─────────────── ev_charging/stations/
│   ├── 2.7 推荐系统API ──────────────── ev_charging/recsys/api/
│   ├── 2.8 反馈与可观测性 ─────────────── ev_charging/recsys/feedback*.py
│   └── 2.9 Nanobot技能封装 ───────────── ev_charging/skills/
│
├── 子任务三：跨市场收益共享引擎 ──────────── carbon_trust/credit/ + ev_charging/recsys/tools/
│   ├── 3.1 碳积分经济系统 ─────────────── carbon_trust/credit/points/
│   ├── 3.2 碳信用合约 ────────────────── carbon_trust/credit/contract/
│   ├── 3.3 碳信用生命周期 ─────────────── carbon_trust/credit/grading.py 等
│   └── 3.4 收益工具与技能 ─────────────── ev_charging/recsys/tools/ + ev_charging/skills/
│
└── 共享基础设施 ──────────────────────────── infrastructure/
    ├── 4.1 Composition Root ───────────── infrastructure/api/composition.py
    ├── 4.2 参数与区域配置 ──────────────── infrastructure/config/
    ├── 4.3 多区域碳数据源 ──────────────── infrastructure/data_sources/
    └── 4.4 核心工具 ───────────────────── infrastructure/core/
```

---

## 子任务一：全链路碳效可信追溯

> 技术路线：区块链+同态加密 → "行为-碳排-效益"全链路可信追溯 → LCA方法量化发电侧/输电侧/用电侧全链条碳排放 → ZKP验证 → 智能合约自动碳积分核发

### 1.1 LCA碳核算引擎

**文件夹**：`carbon_trust/engine/`

| 文件 | 模块职责 | 对应的子任务功能点 |
|------|---------|------------------|
| `physical_models.py` | 纯函数物理模型库：电池内阻(Arrhenius温度+SOC非线性)、充电桩效率(负载率)、BMS冷却、动态电网损耗、电池制造摊销 | 量化"用电侧"全链条碳排放的物理基础 |
| `realtime_engine.py` | V5实时LCA引擎：5分钟分辨率，处理单episode或流式episode | 实时碳效追溯的核心计算引擎 |
| `batch_engine.py` | V4批处理LCA引擎：处理4场景(Office/Residential/Commercial/Highway)全量数据 | 批量碳核算与历史追溯 |
| `cef_curve.py` | 5分钟CEF曲线生成(288点/天)：风电功率曲线(高度外推+密度修正)、光伏温度衰减、6源残荷分解 | 量化"发电侧"碳排放的时间分辨率 |
| `monte_carlo.py` | 向量化Monte Carlo：1000次模拟/episode，4参数联合扰动(煤电CEF/制造排放/网损/充电效率)，95%置信区间 | 碳核算不确定性量化，支撑可信度评估 |
| `sensitivity.py` | Morris全局敏感性分析：5参数(R=10轨迹)，识别对碳排放影响最大的参数 | 识别碳核算中关键敏感参数 |
| `carbon_model.py` | 统计碳强度拟合：Ridge回归 / GradientBoosting / 混合模式 | 物理模型+统计模型双保险 |
| `carbon_corrector.py` | 统计校正层：学习物理模型与实际数据的偏差(GradientBoosting/Linear) | 提升碳核算准确率至≥90% |
| `deep_forecast.py` | 深度学习CI预测：LSTM + Transformer架构(PyTorch) | 碳强度时序预测的深度学习方案 |
| `feature_builder.py` | UK混合模型特征工程：气象+时间+滞后特征 | 多区域碳强度预测的特征基础 |
| `uk_physical_models.py` | UK双轨CEF(直接/运营 + 生命周期) | UK区域碳核算的物理模型 |
| `contracts.py` | 引擎返回类型：ScenarioResult, BatchLcaResult (frozen dataclass) | 引擎接口契约 |
| `report_io.py` | CSV写入与控制台报告格式化 | 碳核算结果输出 |

**对应考核指标**：碳效计算准确率 ≥ 90%

### 1.2 碳强度预测

**文件夹**：`carbon_trust/forecast/`

| 文件 | 模块职责 | 对应的子任务功能点 |
|------|---------|------------------|
| `forecaster.py` | 向后兼容CarbonIntensityForecaster(委托到v23或合成回退) | 碳强度预测的统一入口 |
| `v23/__init__.py` | v23包：多输出单模型，ShortTermCIForecaster | 生产级预测器入口 |
| `v23/forecast.py` | 多输出单模型7天CI预测 | 中长期碳强度趋势预测 |
| `v23/forecast_7day.py` | 7天半小时分辨率CI预测 | 细粒度中长期预测 |
| `v23/clean_forecast.py` | 严格无数据泄漏的多输出CI预测 | 生产可靠的碳强度预测 |
| `v23/clean_forecast_st.py` | 防泄漏短期(≤24h)CI预测器 | 短期实时碳强度预测 |
| `v23/clean_forecast_st_quantile.py` | 概率(分位数/conformal)短期预测器 | 带不确定性估计的短期预测 |
| `v23/physics_forecast.py` | 物理分解碳强度预测 | 基于物理机制的预测方案 |
| `v23/walkforward.py` | 走查验证(扩展窗口) | 预测模型验证方法论 |
| `v23/archive/` | 20+归档实验脚本(消融/泄漏测试/Elexon/HMM等) | 历史实验记录 |

**对应考核指标**：为子任务二的充电策略提供碳强度信号

### 1.3 信任验证层

**文件夹**：`carbon_trust/trust/`

| 文件 | 模块职责 | 对应的子任务功能点 |
|------|---------|------------------|
| `manifest.py` | InputManifest：记录每个数据源的{source_name, fetch_url, fetch_time, data_hash(SHA-256)} | 碳足迹溯源完整度≥98%的数据基础 |
| `receipt.py` | CalculationReceipt：{input_manifest_hash, config_hash, parameters_snapshot, intermediate_checkpoints, result_hash} | 计算过程可审计、可追溯 |
| `signed_assertion.py` | HMAC-SHA256签署碳核算声明(含过期时间) | 碳核算结果的密码学可信声明 |
| `hash_chain.py` | SHA-256 append-only哈希链(episode碳指标) | 碳足迹不可篡改链式存证 |
| `verify.py` | 独立验证脚本：重新获取数据→重新计算→对比 | 任何人可独立验证碳核算结果 |
| `merkle.py` | Merkle树：聚合、包含证明生成与验证 | 碳数据的聚合证明 |
| `protocols.py` | Protocol接口：AssertionSigner, HashChainBuilder, LedgerAnchor, PrivateAggregationEngine | 信任层的依赖倒置接口 |
| `adapters.py` | 适配器：将自由函数包装为Protocol兼容类 | 信任层的Composition适配 |

**子文件夹**：

| 子文件夹 | 文件 | 职责 |
|---------|------|------|
| `ledger/` | `block_ledger.py` | Merkle链式append-only JSONL区块账本(防篡改检测) — 区块链存证的软件实现 |
| `ledger/` | `anchor.py` | 适配器：将碳信用/回执锚定到Merkle区块账本 |
| `ledger/` | `fabric_anchor.py` | Fabric兼容账本锚定外观：保留 Hyperledger Fabric 风格返回契约，底层委托本地 Merkle 区块账本 |
| `he/` | `paillier.py` | Paillier 加法同态加密：支持跨域指标密文求和 |
| `he/` | `collaborative.py` | 跨组织私有聚合引擎：实现“数据不出域、计算可协同” |
| `zkp/` | `pedersen.py` | Pedersen承诺(RFC 3526 Group 14, 加法同态, 完美隐藏) — 零知识证明基础 |
| `zkp/` | `range_proof.py` | 非交互式(Fiat-Shamir)零知识范围证明(位分解) — ZKP验证碳足迹 |
| `zkp/` | `zk_assertion.py` | ZK绿电比例断言：证明green%≥阈值而不泄露精确值 |

**对应考核指标**：碳足迹溯源完整度 ≥ 98%、碳交易凭证合规性 100%

### 1.4 碳信用管理（基础部分）

**文件夹**：`carbon_trust/credit/`（基础模块，子任务三进一步扩展）

| 文件 | 模块职责 | 对应的子任务功能点 |
|------|---------|------------------|
| `grading.py` | 双层碳信用分级：电网均值比较 + 场景排名叠加(A/B/C) | 碳信用的可信分级 |
| `additionality.py` | 三测试额外性评估(壁垒/性能/惯例，CCER启发) | 判断减排是否"额外" |
| `anti_double_count.py` | 唯一信用ID(SHA-256) + append-only JSONL注册表 | 防双重计算 |
| `streaming_ranker.py` | O(log N)实时碳信用分级(SortedList) | 实时流式碳信用管理 |
| `protocols.py` | Protocol接口：CreditGrader, AdditionalityAssessor, CreditRegistry | 碳信用的依赖倒置接口 |
| `adapters.py` | 适配器：将自由函数包装为Protocol兼容类 | 碳信用的Composition适配 |

---

## 子任务二：个性化充电策略生成

> 技术路线：强化学习动态策略引擎 → 融合用户行为/实时场景/碳效数据 → 多目标优化(成本最小+碳减排最大) → 边缘计算实时响应 → 多模态交互(语音/AR)

### 2.1 用户画像与偏好学习

**文件夹**：`ev_charging/recsys/`（画像相关模块）

| 文件 | 模块职责 | 对应的子任务功能点 |
|------|---------|------------------|
| `profile.py` | 权威用户画像模型：BaseProfile(碳效/费用/时间敏感度，[0,1]浮点数) | 多维用户偏好建模 |
| `profile_manager.py` | EMA学习引擎：增量画像更新(原子读-改-写) | 用户偏好的持续学习 |
| `cold_start.py` | 冷启动初始化：中性0.5或3问题问卷 | 新用户快速接入 |
| `feature_extractor.py` | 关键词+反馈→[0,1]敏感度(确定性纯函数) | 用户特征提取 |
| `segmenter.py` | 6类用户分群(PASSIVE, TECH_SAVVY等, 表驱动) | 用户分群个性化 |

### 2.2 多目标充电优化器

**文件夹**：`ev_charging/recsys/`（优化相关模块）

| 文件 | 模块职责 | 对应的子任务功能点 |
|------|---------|------------------|
| `optimizer.py` | 多目标充电优化器：碳效+费用Pareto排序 | "碳效-经济性"双目标优化核心 |
| `tariff.py` | 分时电价模型(从recsys.yaml加载) | 经济性维度建模 |
| `ci_forecast.py` | CIProvider Protocol + TariffBasedCIProvider默认 | 碳效维度信号提供 |
| `station.py` | Station数据类 + haversine距离 + find_nearby | 充电站距离维度 |
| `strategy.py` | 策略生命周期状态机(pending→active→completed/cancelled) | 策略管理 |
| `strategy_adjuster.py` | BaseProfile→优化器参数桥接(碳效/费用/时间权重) | 个性化参数传递 |
| `preference_fusion.py` | 画像权重 vs 单轮显式偏好融合 | 动态偏好融合 |

### 2.3 强化学习策略引擎

**文件夹**：`ev_charging/recsys/rl/`

| 文件 | 模块职责 | 对应的子任务功能点 |
|------|---------|------------------|
| `charging_env.py` | Gym风格充电RL环境：零外部依赖，state=[soc, ci, tariff, hours_remaining, distance, availability]，action=充电功率调节 | 强化学习动态策略生成的环境基础 |
| `train_policy.py` | 离线CEM训练策略产物导出：支持 `linear_softmax` / `sac_compat` 两类 JSON 策略，无 pickle，可安全加载 | RL策略离线训练 |
| `policy_sync.py` | 边缘-云策略快照同步：优先读取本地 `workspace/policy.json`，缺失时由内置 bundled 策略播种，云端新快照可覆盖本地 | 边缘云协同策略更新 |
| `sac_compat.py` | 轻量 SAC 兼容 actor：温度控制 softmax 权重输出 + 熵置信度，面向边缘端推理 | SAC风格动态策略生成与边缘侧轻量部署 |
| `rl_strategy.py` | RL策略适配器：作为确定性优化器的可选增强层，支持 linear_softmax / sac_compat 双策略载入 | RL策略与推荐系统的集成 |

**文件夹**：`ev_charging/recsys/workspace/`

| 文件 | 模块职责 | 对应的子任务功能点 |
|------|---------|------------------|
| `policy.json` | 默认本地策略快照：由 bundled 策略播种后的工作区副本，供 API / orchestrator / nanobot 共用 | 边缘端默认策略落地与统一读取入口 |
| `cloud_policy.json` | 默认云端策略快照示例：mtime 更新后可覆盖本地工作区快照 | 云边策略同步与热更新演示 |

### 2.4 LLM Agent图

**文件夹**：`ev_charging/recsys/agents/`

| 文件 | 模块职责 | 对应的子任务功能点 |
|------|---------|------------------|
| `intent_parser.py` | 多约束自然语言意图解析(LLM Value Point #1) | 理解用户充电需求("找附近绿电最多的站") |
| `narrator.py` | 跨域推理叙述器 + 基础验证器(LLM VP #2) | 生成可理解的充电建议("选择B站—省10元减0.3kg CO₂") |
| `proactive.py` | 主动洞察引擎：CI异常检测 + 行为模式识别(LLM VP #3) | 主动推送充电时机建议 |
| `memory.py` | 多轮对话上下文管理 | 多轮对话支持 |
| `orchestrator.py` | Agent编排图：IntentParser→(Forecast∥Tariff)→Optimizer→Narrator，并输出对话链路使用的策略来源状态 | Agent调度的核心编排 |

### 2.5 多模态交互

**文件夹**：`ev_charging/recsys/modal/`

| 文件 | 模块职责 | 对应的子任务功能点 |
|------|---------|------------------|
| `asr.py` | 语音转文本(faster-whisper, 无安装时no-op降级) | 语音指令输入 |
| `tts.py` | 文本转语音(edge-tts, Microsoft Edge免费TTS) | 语音建议输出 |
| `ar_payload.py` | AR导航载荷合约(JSON Schema, 客户端渲染) | AR导航交互 |

### 2.6 充电站基础设施

**文件夹**：`ev_charging/stations/`

| 文件 | 模块职责 | 对应的子任务功能点 |
|------|---------|------------------|
| `charging_stations.py` | Open Charge Map(OCM)站点获取器 + 本地JSON缓存 | 充电站数据获取 |
| `station_routing.py` | 高德地图驾车路线API + 模拟可用性模型 | 充电站导航路由 |

### 2.7 推荐系统API

**文件夹**：`ev_charging/recsys/api/`

| 文件 | 模块职责 | 对应的子任务功能点 |
|------|---------|------------------|
| `recommend.py` | 确定性充电推荐端点(Layer 1, 无LLM)，响应 `config` 暴露当前策略来源/同步时间/本地快照路径，`/health` 暴露 policy 状态 | 基础充电推荐API |
| `chat.py` | Nanobot驱动的多轮对话充电建议；nanobot 与 fallback 两条路径都透传 `policy_status`，对齐推荐 API 的策略来源可观测性 | 智能对话式充电建议 |
| `voice.py` | ASR→Chat→TTS语音端点 | 语音交互API |
| `profile_api.py` | 画像+反馈CRUD端点 | 用户画像管理API |

### 2.8 反馈与可观测性

**文件夹**：`ev_charging/recsys/`（反馈相关模块）

| 文件 | 模块职责 | 对应的子任务功能点 |
|------|---------|------------------|
| `dialogue_adapter.py` | 基于画像的对话适配(6类分群特定风格) | 个性化对话风格 |
| `feedback.py` | 反馈数据模型：ChargingFeedback + 显式/推断子类 | 用户反馈数据结构 |
| `feedback_collectors.py` | 显式(评分/文本) + 隐式(调整/取消)收集器 | 多渠道反馈收集 |
| `feedback_aggregator.py` | 反馈归一化 + 3D(碳效/费用/时间)聚合 | 反馈聚合分析 |
| `feedback_monitor.py` | 基于JSONL的反馈质量监控(健康评分) | 反馈质量监控 |
| `observability.py` | 延迟计时器 + JSONL事件日志 + 纯函数KPI聚合 | 系统可观测性 |

**文件夹**：`ev_charging/recsys/storage/`

| 文件 | 模块职责 |
|------|---------|
| `sqlite_profile_store.py` | SQLite WAL用户画像存储(JSON blob, 读-改-写串行化) |
| `jsonl_feedback_log.py` | Append-only JSONL反馈事件日志(真相源, 可重放) |
| `ids.py` | 确定性ID/匿名哈希工具 |

### 2.9 Nanobot技能封装

**文件夹**：`ev_charging/skills/`

| 文件 | 模块职责 | 对应的子任务功能点 |
|------|---------|------------------|
| `nanobot_ev_recommend.py` | EV充电策略推荐技能(路线分析+站点推荐，共享 `workspace/policy.json` 策略快照) | 充电策略推送的Agent技能封装 |
| `nanobot_carbon_verify.py` | 碳效验证技能(LCA + Dashboard) | 碳效验证的Agent技能封装 |
| `nanobot_carbon_points.py` | 碳积分查询与兑换技能 | 碳积分服务的Agent技能封装 |

---

## 子任务三：跨市场收益共享引擎

> 技术路线：构建电力市场+碳交易市场+商超积分体系跨市场分配模型 → 智能合约自动执行多方收益分配 → 区块链存证收益分配过程 → "减排-收益-再减排"正向激励循环

### 3.1 碳积分经济系统

**文件夹**：`carbon_trust/credit/points/`

| 文件 | 模块职责 | 对应的子任务功能点 |
|------|---------|------------------|
| `conversion.py` | 减排量→积分转换(RATE_PER_KG × 等级乘数) | 碳减排量转化为可交易积分 |
| `points_ledger.py` | Append-only JSONL积分交易日志(确定性txn_id, 去重) | 积分交易不可篡改记录 |
| `points_service.py` | 积分服务层：余额查询/兑换/目录(ApiEnvelope) | 积分经济的服务API |
| `redemption_catalog.py` | 跨场景兑换目录(充电优惠券/停车折扣/购物积分) | 商超积分体系对接 |

### 3.2 碳信用合约

**文件夹**：`carbon_trust/credit/contract/`

| 文件 | 模块职责 | 对应的子任务功能点 |
|------|---------|------------------|
| `credit_contract.py` | 碳信用合约状态机(发行/兑换/转让)，基于PointsLedger | 智能合约自动执行碳积分核发与权益兑换 |

### 3.3 碳信用生命周期管理

**文件夹**：`carbon_trust/credit/`（已在子任务一1.4中列出，此处强调收益分配视角）

| 文件 | 收益分配视角的职责 |
|------|------------------|
| `grading.py` | 碳信用A/B/C分级决定积分乘数(1.0/0.7/0.3) |
| `additionality.py` | 额外性评估决定碳信用是否有资格进入交易市场 |
| `anti_double_count.py` | 防双重计算确保同一减排量不被多方计入 |
| `streaming_ranker.py` | 实时流式分级支持实时积分核算 |

### 3.4 收益工具与技能

**文件夹**：`ev_charging/recsys/tools/`

| 文件 | 模块职责 | 对应的子任务功能点 |
|------|---------|------------------|
| `registry.py` | 工具注册表：JSON Schema定义 + LLM函数调用分发 | 碳积分查询/兑换/余额等工具，供Agent调用 |

**文件夹**：`ev_charging/skills/`

| 文件 | 收益分配视角的职责 |
|------|------------------|
| `nanobot_carbon_points.py` | 碳积分查询与兑换的Agent技能封装 |

### 3.5 待实现模块（跨市场收益分配核心）

> 以下为任务书中要求但尚未实现的模块：

| 模块 | 描述 | 计划位置 |
|------|------|---------|
| Shapley值分配模型 | 量化用户/运营商/电网的边际贡献权重 | `carbon_trust/credit/shapley.py` |
| 电力市场结算 | 电价优惠/调峰收益自动结算 | `carbon_trust/credit/settlement/` |
| 碳交易市场对接 | 碳信用在碳交易市场的定价与交易 | `carbon_trust/credit/trading/` |
| 跨市场智能合约 | 电-碳-商三方收益自动分配合约 | `carbon_trust/credit/smart_contract/` |

---

## 共享基础设施

### 4.1 Composition Root

**文件夹**：`infrastructure/api/`

| 文件 | 模块职责 |
|------|---------|
| `composition.py` | **Composition Root**：唯一的接线点，将所有具体实现(carbon_trust + ev_charging)组装到一起 |
| `core.py` | V4向后兼容API入口(run_lca_accounting) |
| `v5_core.py` | V5 API入口(run_lca_accounting_v5, 委托到Composition Root) |
| `dashboard_data.py` | Dashboard JSON导出(聚合积分/信用账本供前端渲染) |

### 4.2 参数与区域配置

**文件夹**：`infrastructure/config/`

| 文件 | 模块职责 |
|------|---------|
| `params.yaml` | 所有物理参数：CEF基准、电池参数、MC分布、EM配置、SustainGym配置 |
| `regions.yaml` | 多区域配置：上海(cn-east-shanghai)、UK、CAISO(us-ca-caiso)等 |
| `constants.py` | 集中化Python常量(COAL_LCA_CEF=852.5, COAL_DIRECT_CEF=775.0等) |

**文件夹**：`ev_charging/recsys/config/`

| 文件 | 模块职责 |
|------|---------|
| `recsys.yaml` | 分时电价表(上海公共/居民)、分群阈值、优化器默认参数 |

### 4.3 多区域碳数据源

**文件夹**：`infrastructure/data_sources/`（16个模块）

| 文件 | 模块职责 |
|------|---------|
| `types.py` | RealTimeCarbonResult数据类 + RealTimeCarbonSource抽象基类 |
| `registry.py` | 区域注册表 + 实时碳数据源工厂 |
| `cache.py` | 线程安全内存缓存(TTL) |
| `em_source.py` | ElectricityMap实时CI源(小时→5分钟PCHIP插值) |
| `em_data_replacer.py` | 用实时EM数据替换硬编码值 |
| `interpolated.py` | 通用PCHIP插值器源(小时→5分钟转换) |
| `degradation_chain.py` | 3级降级链管理器(EM→固定→NASA, 含置信度) |
| `nasa_weather.py` | NASA POWER API气象数据获取器(上海LCA) |
| `grid_carbon.py` | V4电网碳源(EM→MEE→NASA降级链, 已废弃) |
| `load_profiles.py` | 5分钟(288点)日负荷曲线生成 |
| `moer_source.py` | MOER和SustainGym实时CI源(CAISO区域) |
| `sustaingym_load.py` | SustainGym ACN-Data加载器(Caltech/JPL 501会话) |
| `gridcharge_load.py` | GridCharge苏格兰加载器(500万+会话, 6+区域) |
| `uk_grid_carbon.py` | UK国家电网碳强度API(区域CI + 燃料结构, 30分钟) |
| `uk_data_loader.py` | UK统一数据集加载器(NASA气象 + NESO发电结构 + CI) |
| `uk_dataset_builder.py` | UK统一数据集构建器(30分钟分辨率对齐NASA/NESO) |

### 4.4 核心工具

**文件夹**：`infrastructure/core/`

| 文件 | 模块职责 |
|------|---------|
| `envelope.py` | 统一API响应信封 + 错误码表(recsys + credit共享) |

---

## CLI入口脚本

**文件夹**：`scripts/`（共 18 个；下面列出关键入口，完整清单 + 职责见 `scripts/README.md`）

| 文件 | 职责 | 对应子任务 |
|------|------|----------|
| `carbon_api_server.py` | 碳积分 API 服务（端口 8080，FastAPI + uvicorn） | 跨任务 |
| `mock_sglang_server.py` | sglang 本地 mock（macOS 开发用，端口 30000） | 跨任务 |
| `lca_6.py` / `lca_12.py` | V4 批处理 LCA（6 月 / 12 月电力统计） | 子任务一 |
| `run_uk_lca.py` | UK LCA 管道：GridCharge→混合碳模型→逐 episode LCA | 子任务一 |
| `train_uk_model.py` / `train_uk_forward_models.py` | UK 24h / 7 天 CI 预测模型训练 | 子任务一 |
| `demo_personalization.py` | 个性化 Demo：冷启动→5 轮反馈→画像演化 | 子任务二 |
| `sglang_full_flow_demo.py` | sglang + nanobot 全链路 Demo | 子任务二 |

---

## 测试结构

### 顶层集成测试 (`tests/`, 30个文件)

| 测试文件 | 对应子任务 | 测试内容 |
|---------|----------|---------|
| `test_physical_models.py` | 子任务一 | 电池/电网/充电桩/BMS物理函数 |
| `test_numerical_benchmarks.py` | 子任务一 | 物理模型数值精度基准 |
| `test_statistical.py` | 子任务一 | 统计碳模型 |
| `test_integration.py` | 子任务一 | LCA管道端到端集成 |
| `test_run_batch_lca.py` | 子任务一 | 批处理LCA引擎入口(Protocol注入) |
| `test_dual_track_cef.py` | 子任务一 | UK双轨CEF |
| `test_report_io.py` | 子任务一 | CSV写入与控制台报告 |
| `test_literature.py` | 子任务一 | 文献交叉验证 |
| `test_em_history.py` | 子任务一 | EM API历史数据 |
| `test_v4_trust_credit.py` | 子任务一+三 | V4信任+碳信用模块 |
| `test_v5_modules.py` | 子任务一 | V5模块(实时引擎/CEF/流式排名) |
| `test_v5_uk.py` | 子任务一 | V5 UK区域支持 |
| `test_merkle.py` | 子任务一 | Merkle树(Phase 23A, T1-1) |
| `test_block_ledger.py` | 子任务一 | 区块账本(Phase 23A, T1-2) |
| `test_ledger_anchor.py` | 子任务一 | 账本锚定适配器(Phase 23A, T1-3) |
| `test_verify_chain.py` | 子任务一 | verify --chain(Phase 23A) |
| `test_pedersen.py` | 子任务一 | Pedersen承诺(Phase 23B, T2-1) |
| `test_range_proof.py` | 子任务一 | 范围证明(Phase 23B, T2-2) |
| `test_zk_assertion.py` | 子任务一 | ZK绿电比例断言(Phase 23B, T2-3) |
| `test_points_ledger.py` | 子任务三 | 积分账本(Phase 23C, T3-1) |
| `test_credit_contract.py` | 子任务三 | 碳信用合约状态机(Phase 23C, T3-2) |
| `test_conversion.py` | 子任务三 | 减排量→积分转换(Phase 23C, T3-3) |
| `test_redemption_catalog.py` | 子任务三 | 兑换目录(Phase 23C, T3-4) |
| `test_points_service.py` | 子任务三 | 积分服务层(Phase 23C, T3-5) |
| `test_charging_env.py` | 子任务二 | 充电RL环境(Phase 23D, T4-1) |
| `test_rl_strategy.py` | 子任务二 | RL策略适配器(Phase 23D, T4-3) |
| `test_dashboard_data.py` | 子任务三 | Dashboard数据导出(Phase 23E, T5-1) |
| `test_recsys_full.py` | 子任务二 | 推荐系统完整测试 |
| `test_recsys_integration.py` | 子任务二 | 推荐系统集成测试 |
| `test_task3_e2e.py` | 全任务 | 任务三端到端集成(Phase 23F) |

### 推荐系统单元测试 (`ev_charging/recsys/tests/`, 29个文件)

| 测试文件 | 对应模块 |
|---------|---------|
| `test_profile.py` | 用户画像模型 |
| `test_profile_manager.py` | EMA学习引擎 |
| `test_cold_start.py` | 冷启动初始化 |
| `test_feature_extractor.py` | 特征提取 |
| `test_segmenter.py` | 用户分群 |
| `test_storage.py` | SQLite画像 + JSONL反馈 + 确定性ID |
| `test_feedback.py` | 反馈数据模型 |
| `test_feedback_collectors.py` | 反馈收集器 |
| `test_feedback_aggregator.py` | 反馈聚合 |
| `test_feedback_monitor.py` | 反馈质量监控 |
| `test_observability.py` | 可观测性 |
| `test_strategy.py` | 策略状态机 |
| `test_optimizer_time.py` | 优化器时间维度 + 策略调整器 |
| `test_preference_fusion.py` | 偏好融合 |
| `test_dialogue_adapter.py` | 对话适配 |
| `test_profile_api.py` | 画像API端点 |
| `test_envelope.py` | 统一响应信封 |
| `test_api_user_id.py` | user_id传播 |
| `test_chat_nanobot.py` | Nanobot tools_used传播 |
| `test_orchestrator_profile.py` | 编排器画像加载 |
| `test_orchestrator_user_id.py` | 编排器user_id传播 |
| `test_p3_5_proactive_wiring.py` | 主动引擎集成 |
| `test_p5_1_infra.py` | 测试基础设施自检 |
| `test_e2e_llm.py` | sglang + LLM端到端 |

---

## 数据集与输出

### 输入数据集

| 目录 | 文件 | 用途 |
|------|------|------|
| `data/` | `EV_Dataset_{Office,Residential,Commercial,Highway}.csv` | V4四场景EV充电数据(~87万行) |
| `data/sustaingym/` | `evcharging/caltech/Summer_2021.csv.gz` | Caltech 501个真实充电会话 |
| `data/gridcharge/` | 苏格兰GridCharge数据 + GridCharge子项目 | 500万+充电会话 |
| `data/uk_aligned/` | NESO发电结构 + NASA气象 + OpenMeteo | UK统一数据集 |
| `data/nasa_carbon_*.csv` | 11个预计算碳曲线 | 离线碳曲线缓存 |

### 生成产物（不入库，可重新生成）

| 目录 | 用途 | 生成方式 |
|------|------|---------|
| `results/` | LCA输出CSV（4场景+UK） | `scripts/lca_12.py` 等 |
| `models/` | 训练好的混合碳模型 | `scripts/train_uk_model.py` |
| `out/dashboard/` | 前端Dashboard(暗色奢华主题) | `dashboard_data.py` |
| `out/verification/` | benchmark 验证报告（19 项 KPI + 性能微基准） | `benchmark/verify_*.py` |
| `data/nasa_carbon_*.csv` | 预计算碳曲线缓存 | 运行时自动生成 |

---

## 文件统计

| 类别 | 数量 |
|------|------|
| 顶层Python包 | 4 (`carbon_trust`, `ev_charging`, `infrastructure`, `api`) |
| Python源文件 | ~259（含 `ev_charging/recsys/`、`benchmark/`） |
| 测试文件 | 77（30 顶层 + 47 recsys 子目录） |
| CLI脚本 | 18（详见 `scripts/README.md`） |
| Benchmark 验证 | 14 verify_*.py + perf_micro_bench.py（详见 `benchmark/README.md`） |
| 配置文件 | 4（params.yaml, regions.yaml, recsys.yaml, constants.py） |
| 数据集目录 | 4（data/, data/sustaingym/, data/gridcharge/, data/uk_aligned/） |
| 总测试数 | 975（含 13 LLM tool-call 回归 + 19 KPI benchmark） |
