# 建设任务三 建设思路 — 面向多模态交互的 EV 个性化充电策略生成引擎

> 状态快照：2026-06-16 ｜ 分支 `forecast/v23-shortterm-ci` ｜ Phase 22 进度 **26/26 ✅ 完成** ｜ Phase 23 进度 **完成（T1-5 optional 除外）**
> 本文是对当前建设思路的"树立"——既讲清设计第一性原理与已落地能力，也诚实标注尚未接通的环节，刻意区分"已建可演示"与"零件就绪但未接线"，避免重蹈"名实不符"。

---

## 一、一句话建设思路

> 用**「确定性层1 承载 80% 可验证计算 + LLM 层2 承载 3 个不可替代价值点」**的两层架构，把"必须正确的数字"与"必须自然的语言"物理隔离；以 **Protocol 依赖注入 + recsys 自包含**建立单向模块纪律；再以**「采集 → 数值化画像 → EMA 学习 → optimizer 消费 → 对话适配」**个性化主链，把"个性化"做成名实相符、可重放、可审计的闭环——其中 SQLite 画像被定位为 JSONL 反馈事件流的物化视图，继承碳核算地基"任何人可独立重验"的可信哲学。

---

## 二、三段式总体架构

```
┌── 地基层（已工业化，V4–V6）──────────────────────────────────┐
│  engine/  物理碳核算：Arrhenius/SOC/BMS/grid-loss + Monte Carlo(1000) + 三视角CEF │
│  credit/  碳信用分级 + 额外性三测试 + 防双重计算(确定性ID+JSONL注册)             │
│  trust/   InputManifest(SHA-256溯源) + CalculationReceipt(审计) + 独立 verify    │
│  forecast/ v23 短期碳强度预测（LightGBM+XGB+CatBoost）                          │
└──────────────────────────────── ▲ 经 api/composition.py 组合根注入 ────────────┘
┌── 产品层 recsys/（建设任务三主体）──────────────────────────────────────────┐
│  层1（确定性，无需GPU，覆盖80%）: tariff(分时电价) + station + optimizer(多目标) │
│       → POST /recommend 返回结构化 JSON + receipt_id                            │
│  层2（LLM增值，sglang+nanobot，20%高价值）:                                      │
│       价值点1 多约束意图理解 · 价值点2 跨域推理叙事 · 价值点3 主动异常洞察        │
│       → POST /chat、/voice                                                       │
│  个性化闭环（Phase 22 新增）: profile(画像) + profile_manager(EMA) +             │
│       feature_extractor + segmenter + cold_start + feedback*(采集/聚合/监控) +   │
│       strategy_adjuster(画像→optimizer 权重)                                     │
└────────────────────────────────────────────────────────────────────────────────┘
```

**为什么这样分？** 建设任务三字面是"用 LLM 生成个性化充电策略"。天真实现会让 LLM 端到端既算碳/费用又输出话术——结果数字不可审计、幻觉无法兜底。本架构反其道：**碳/费用/排名等"必须可复现"的量全部由确定性引擎产出**（可单测、可 receipt 重验、无 GPU 可跑）；**LLM 只被请到传统方案真正无法替代的三个位置**，且受两条硬约束钳制：

1. **LLM 永远不计算数字**——所有数字来自确定性 tool 结果。
2. **数值落地验证器（GroundingValidator）**——断言 LLM 输出里每个数字都能在 tool 结果中找到，否则拒绝。

---

## 三、五根支柱（设计原则）

### 1. 两层隔离：正确性与自然性分治
层1 是 `recsys/optimizer.py` 等纯确定性、frozen dataclass、可并发安全的基元；层2 是 `agents/{intent_parser, narrator(+GroundingValidator), proactive(+AnomalyDetector)}`。层1 对层2 是**被调用**关系，故**层1 可独立交付**（Phase 21A/B/C 全部完成，recsys 全套测试通过）。

### 2. 双向模块纪律
- **地基侧走依赖倒置**：`credit/protocols.py`、`trust/protocols.py` 定义 `@runtime_checkable` Protocol；`api/composition.py` 作为**唯一组合根**用 `create_lca_pipeline(grader=…)` 注入策略，默认回退内联的 `Function*` 适配器。"用哪套分级规则/怎么签名"成为可替换策略。
- **产品侧走严格自包含**：`recsys/` 只依赖 `recsys.*` 与标准库，外部能力（画像存储/反馈日志/碳强度）一律经 `recsys/protocols.py` 的 `ProfileStore`/`FeedbackLog` 与 `ci_forecast.CIProvider` 注入。**grep 全仓确认 recsys 零真实 import credit/trust**（仅注释/docstring 提及）。

### 3. 个性化主链：确定性、每段可断言（详见第四节）

### 4. 可信哲学向产品侧延续
持久化刻意复刻地基的可重放哲学而非引重型基础设施（决策明确拒绝 Postgres/Kafka/Prometheus）：反馈走 **append-only JSONL**（`YYYY-MM-DD.jsonl`、一行一对象、只追加、损坏行跳过，与 `trust/credit_registry` 同构，是 source-of-truth）；**SQLite 画像 = JSONL 反馈事件流的物化视图**（可由事件流重放重建）。ID 侧 `recsys/storage/ids.py` 自包含复刻 `credit/anti_double_count` 的确定性 ID 风格，使 `strategy_id → feedback_id → credit_id` 端到端可追溯（决策 D5）。

### 5. 并发与正确性纪律
经对抗式代码评审发现并修复了存储层的 **TOCTOU lost-update**（`update` read-modify-write 非原子）与**连接泄漏**：现 `update`/学习全经 `ProfileStore.atomic_update(transform)` 在 **WAL + threading.Lock + 短连接** 的锁+事务内原子执行。所有修复均有 TDD 回归锁定。

---

## 四、个性化闭环主链（Phase 22 核心）

把"个性化"从口号做成事实的那条流水线——确定性、每一段都有单测：

| 段 | 模块 | 机制 | 状态 |
|----|------|------|------|
| ① 采集 | `feature_extractor.py` | 中文关键词 + 反馈信号 → carbon/cost/time ∈[0,1] | ✅ |
| ② 数值化画像 | `profile.py` `BaseProfile` | 收敛 memory/proactive 两套旧结构；敏感度全 [0,1]、权重归一 | ✅ |
| ③ 学习 | `profile_manager.py` | EMA(α=0.1, `new=α·obs+(1-α)·old`) + 反馈步长(±0.05)，经 `atomic_update` 原子 RMW | ✅ |
| ④ **消费(里程碑 D2)** | `strategy_adjuster.py` + `optimizer.py` | `derive_weights_from_sensitivities()` → optimizer carbon/cost/time 三维权重 + `preferred_hours`；optimizer 新增 time 维度（环形偏离惩罚），`time_weight=0` 退化回旧两维（向后兼容护栏） | ✅ 单元层 |
| ⑤ 对话适配 | `ProfileBasedDialogueAdapter`(P3-4) | 按 segment 调整话术 | ⬜ TODO |
| 反馈回流 | `feedback*` + nanobot `collect_feedback`(P3-2) | 反馈 → 聚合 → 更新画像 | ⬜ 零件齐全、运行时未接线 |

**对里程碑 D2 的精确界定（防夸大）**：`test_optimizer_time.py` 已断言"carbon 敏感度高 → carbon_weight > cost_weight"，**"画像 → optimizer 参数"这条函数链是通的**。但 `strategy_adjuster` 目前**只在它自己的单测里被调用**，没有任何 API/orchestrator 消费它。所以正确表述是：**D2 在单元层面达成，不能表述为"个性化已上线"**。

---

## 五、建设任务三 KPI 映射（诚实标注）

| KPI / 能力 | 承载机制 | 状态 |
|-----------|---------|------|
| 碳足迹溯源完整度 ≥ 98% | `trust/`：InputManifest(SHA-256) + Receipt + `python -m trust.verify` 可独立重验 | ✅ 机制就绪（百分比需补对照真值的量化报告） |
| 碳效计算准确率 ≥ 90% | `engine/`：Monte Carlo(1000) + 三视角 CEF + 物理模型 | ✅ 机制就绪（同上待量化标量） |
| 节约充电费用 ≥ 15% | 层1 `tariff` 分时电价 + `optimizer` 多目标（21A.2 DoD 即此） | ✅ 已建 |
| 用户满意度 ≥ 95% | 层2 `narrator` 叙事 + `proactive` 推送 + GroundingValidator 防幻觉 | ◐ 骨架已建；segment 话术适配 P3-4 在建 |
| 碳积分跨场景消费 | 层2 对话引导兑换 + `credit/` 分级/防重 地基 | ◐ 信用地基已建；对话兑换引导 future |
| **个性化（基于画像）** | 采集→数值化→EMA→optimizer 消费（D2） | ◐ 前向链已坐实（单元层）；运行时接线 P3-2/P4-2 在建 |
| **反馈学习闭环** | 反馈模型/采集/聚合/监控 + JSONL | ◐ 零件齐全；反馈→画像运行时回流 P3-2 在建 |

---

## 六、当前真实进度与诚实复盘

**事实基线**：Phase 22 = 15 完了 / 11 TODO。已完成 15 项**全部是可独立单测的基元**（持久化、画像、EMA、提取/分群/冷启动、反馈模型/采集/聚合、optimizer 三维权重）。recsys 全套测试通过、新模块覆盖率 93–100%、模块边界零违规。**它们是装好的零件，还不是装好的机器。**

**最后一公里（尚未接通，是"个性化"真正可验收的门槛）**：
- `orchestrator.py` 尚未 wire `load_profile`/`collect_feedback` 节点（**P3-2**）；聊完天零反馈采集、无 `apply_feedback` 生产调用 → "越用越懂"在产品路径上当前不成立。
- 三个 API（recommend/chat/voice）**均无 `user_id` 字段**，`/profile`、`/feedback` 端点未建（**P4-1/P4-2**）→ "请求→按 user_id 加载画像→喂 optimizer→个性化排名" 这条 HTTP 链未通。
- `proactive` 仍 `new` 空 `UserProfile(user_id)` 而非加载学到的画像（orchestrator 内有显式 `TODO(P1/P3-5)` 自供状）。
- 最直观的验收材料 `scripts/demo_personalization.py`（before/after 个性化演示，**P5-3**）尚未创建——建议优先补。

**文档-代码漂移（本次核实发现，应修正 CLAUDE.md）**：
1. CLAUDE.md 称"engine/ 不在模块级 import credit/trust（Protocol 注入）"，但 `engine/batch_engine.py:33-37`、`realtime_engine.py:43-47` **仍在顶层直接 import credit/trust**，`run_lca_with_dashboard` 也不接 `grader` 参数。Protocol 解耦目前**只在 `api/composition.py` 组合根兑现**，legacy 批处理引擎本体仍直接耦合——属架构演进中间态。
2. CLAUDE.md 多处引用 `credit/adapters.py`、`trust/adapters.py`，但**这两个文件不存在**；`Function*` 适配器内联在 `credit/grading.py`、`trust/signed_assertion.py` 等模块内。

**并发部署风险**：`SqliteProfileStore` 用进程内 `threading.Lock` 串行化，限定单 uvicorn worker；跨进程并发更新需 DB 级锁（文档已诚实标注超出交付范围）。

---

## 七、后续路线（接通闭环的关键顺序）

> 主线是"接线"，不是"造新零件"——零件已基本齐全。

1. **P3-1 → P3-3**：定义画像权重与单轮显式偏好融合规则（D2「本轮显式 > 画像默认」）。
2. **P3-2**（关键）：nanobot 工具链外侧补 `load_profile`/`collect_feedback` 确定性节点 → 运行时真正读画像注入 optimizer、聊后落反馈。
3. **P4-2 → P4-1**：`user_id` 贯穿请求模型 + `/profile`、`/feedback` 端点 → HTTP 端到端个性化。
4. **P3-4 / P3-5**：分群话术适配 + ProactiveEngine 接主链。
5. **P5-2 / P5-3**：改写占位假闭环为真闭环断言 + `demo_personalization.py`（同一 user_id 喂 N 条"我要便宜"反馈 → 权重漂移 → 排名改变，可复现）——**这是验收"个性化名实相符"最有力的故事载体**。
6. 收尾：P4-3 响应信封、P4-4 strategy 端点、P6-1 轻量可观测。
7. 降级/future（决策已定）：RL/SAC、LangGraph(已用 nanobot 替代)、k8s/Kafka/Prometheus、JWT/WebSocket/Webhook 仅以轻量替代或 future 占位，不投入实现。

---

## 八、一句话收束

> 地基扎实、零件齐全、前向链（画像→optimizer）已坐实并有测试护栏；**"个性化"要真正可验收，差的是 P3-2/P4-2/P5-3 这三步运行时接线**。坚持不把 demo/占位/单测能力当成已交付闭环——这正是 Phase 22 在为 Phase 21 的"名实不符"还的债。
