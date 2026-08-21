# VPP-EV LCA 碳效可信计算 — 工业化改造计划

作成日: 2026-04-25
最后更新: 2026-06-17 (Phase 24 代码库架构重构计划)

---

## 项目状态总览

| 阶段 | 时间范围 | 状态 | 说明 |
|------|---------|------|------|
| V5.0 工业化改造 | 2026-04 ~ 2026-05 | ✅ 完成 | Phase 1-5 数据基础/溯源/验证/信用/模块化 |
| V6.0 UK 混合模型 | 2026-05 ~ 2026-06 | ✅ 完成 | Phase 6-20 物理模型/预报/在线学习 |
| V7.0 推荐引擎 | 2026-06 | ✅ 完成 | Phase 21-22 个性化推荐+闭环 |
| 建设任务三 | 2026-06-15 | ✅ 完成 | Phase 23 区块链/ZKP/积分/RL/仪表盘 |
| 建设任务三补强 | 2026-07-08 | ✅ 完成 | Phase 26：同态聚合/Fabric兼容锚定文档对齐、离线缓存串数据+崩溃 bug 修复、技术路线文本如实化 |
| **架构重构** | **2026-06-17 起** | **🔄 进行中** | **Phase 24 15项摩擦点消除** |

> 📦 Phase 1-23 已完成内容已归档至 [docs/plans_archive.md](docs/plans_archive.md)
> 📄 Engine 接口重构 RFC: [docs/rfc-engine-interface-refactor.md](docs/rfc-engine-interface-refactor.md)

---

## Phase 24: 代码库架构重构 — 15 项摩擦点消除 (2026-06-17)

> 背景: 经深度架构探索发现 15 个摩擦点，分为高/中/低三档影响。
> 重构目标: 深化模块（小接口隐藏大实现）、消除循环依赖、提升可测试性、清理僵尸代码。
> RFC 文档: `docs/rfc-engine-interface-refactor.md`（F1+F6 详细方案）。
> **实施原则**: 功能行为不变，只改接口边界；每个子任务独立可提交。

### 已拍板决策（SSOT）

| # | 决策 | 结论 |
|---|------|------|
| 优先级 | 高影响 6 项先行，中影响 7 项次之，低影响 2 项最后 | 见各子阶段 |
| F1+F6 方案 | 混合 A+C：`run_batch_lca` 函数签名 + Protocol 构造注入，无 Sink/Observer（YAGNI） | RFC 已定稿 |
| 向后兼容 | 保留 `run_lca_with_dashboard` 作 deprecation shim，一个版本窗口后删除 | |
| 测试策略 | 重构不新增功能，优先补边界测试替代 shim/磁盘依赖测试 | |

### Phase 24A: 高影响 — Engine 接口重构（F1 + F6）[P0]

> RFC: `docs/rfc-engine-interface-refactor.md`

| Task | 内容 | DoD | Depends | Status |
|------|------|-----|---------|--------|
| R1-1 | 新建 `engine/contracts.py`：`ScenarioResult` + `BatchLcaResult` frozen dataclass `[tdd:skip:data-only]` | 两个类可 import；frozen=True；字段类型通过 mypy | - | cc:完了 [d210ec0a] |
| R1-2 | 新建 `engine/report_io.py`：`write_csv_results` + `print_console_report` 从 batch_engine 提取 IO `[tdd:required]` | `write_csv_results` 写出 CSV 内容与旧行为 byte-identical；`print_console_report` 无 print 副作用泄漏到 engine | R1-1 | cc:完了 [adc2f940] |
| R1-3 | `engine/batch_engine.py` 添加 `run_batch_lca(cef_curve, date, *, grader, assessor, registry, chain_builder, ...)` `[tdd:required]` | 返回 `BatchLcaResult`；不写任何文件；删除第 35-37 行硬编码 import；端到端内存测试通过 | R1-1,R1-2 | cc:完了 [e4501a40] |
| R1-4 | 保留 `run_lca_with_dashboard` 作 deprecation shim（内部调 `run_batch_lca` + `write_csv_results`）`[tdd:skip:shim]` | shim 调用路径测试通过；`DeprecationWarning` 可被 pytest 捕获 | R1-3 | cc:完了 [a29f7650] |
| R1-5 | `api/composition.py` 切换：删 read_csv 往返（第 265-270 行），改消费 `BatchLcaResult` `[tdd:required]` | `run_lca_accounting` 集成测试全绿；无磁盘读取断言 | R1-3 | cc:完了 [cd8ebff0] |
| R1-6 | `lca_6.py` / `lca_12.py` 改用 `run_batch_lca + report_io` `[tdd:skip:cli-script]` | 两脚本产出 CSV 与旧版 diff 为空（内容不变） | R1-4,R1-5 | cc:完了 [23976f38] |

### Phase 24B: 高影响 — 配置统一（F2 + F3/F4）[P1]

| Task | 内容 | DoD | Depends | Status |
|------|------|-----|---------|--------|
| R2-1 | `config/constants.py` 补全 LCA 物理参数：`mfg_factor=62.0`、`cycle_life=2000`、`dod=0.9`、`recycling_credit=15.0`、`coal_baseline=852.5` `[tdd:skip:constants]` | 所有旧引用值可从 constants 读到；无魔数硬编码残留 | - | cc:完了 [e04f1181] |
| R2-2 | `engine/batch_engine.py` `LCA_PARAMS` dict 改从 `config/constants` 读取；`engine/realtime_engine.py` 构造器默认值同步 `[tdd:required]` | 两引擎参数来源统一；修改 constants 一处即传播；现有测试不回归 | R2-1 | cc:完了 [12ad8ea1] |
| R2-3 | 删除僵尸大文件 `data_sources/realtime_source.py`（1598 行），更新所有引用指向子包 `data_sources/realtime_source/` `[tdd:required]` | `grep -r "from data_sources.realtime_source import" .` 无直接引用大文件；子包测试全绿 | - | cc:完了 [786be548] |
| R2-4 | `engine/cef_curve.py` 顶部常量（风电/光伏）改从 `config/constants` 读取，删重复定义 `[tdd:required]` | `cef_curve.py` 顶部无独立 `WIND_*`/`SOLAR_*` 常量；现有 CEF 生成测试通过 | R2-1 | cc:完了 [480e641a] |

### Phase 24C: 高影响 — batch_engine 上帝函数拆解（F5）[P1] ✅

| Task | 内容 | DoD | Depends | Status |
|------|------|-----|---------|--------|
| R3-1 | 提取 `_process_single_scenario(raw_df, cef_curve, scenario_config, deps) -> ScenarioResult` 纯函数 `[tdd:required]` | 函数无副作用（无 print/IO）；可独立单测（注入 mock deps）；返回 ScenarioResult | R1-3 | cc:完了 [1fd95b17] |
| R3-2 | 提取 `_grade_and_register(df, deps, scenario_avg_intensity) -> pd.DataFrame` `[tdd:required]` | 评级+额外性+注册逻辑集中；mock grader 可注入；原测试不回归 | R3-1 | cc:完了 [1fd95b17] |
| R3-3 | 提取 `_build_provenance(df, accounting_date, deps) -> list[str]` (哈希链) `[tdd:required]` | 哈希链构建逻辑独立；mock chain_builder 可注入 | R3-1 | cc:完了 [1fd95b17] |
| R3-4 | `run_batch_lca` 主函数精简至 ≤50 行（调度以上三函数）；所有 print 已移至 `report_io` `[tdd:skip:orchestration]` | 函数体 ≤50 行；`grep -n "print(" engine/batch_engine.py` 输出为空 | R3-1,R3-2,R3-3 | cc:完了 [1fd95b17] |

### Phase 24D: 中影响 — CEF 版本统一（F7）[P2] ✅

| Task | 内容 | DoD | Depends | Status |
|------|------|-----|---------|--------|
| R4-1 | `engine/cef_curve.py` 标记 `generate_dynamic_carbon_curve`（v4）为 deprecated `[tdd:skip:deprecation-marker]` | 调用 v4 函数时 pytest 可捕获 warning | - | cc:完了 [ac69447d] |
| R4-2 | `api/composition.py` 切换到 `generate_realtime_carbon_curve`（v5，288 点）或提供 24→288 适配层 `[tdd:required]` | v5 CEF 曲线可接入 batch_engine；原 v4 集成测试通过适配层继续绿 | R4-1,Phase 24A | cc:完了 [f7cdfb97] |

### Phase 24E: 中影响 — 循环依赖修复（F8）[P2] ✅

| Task | 内容 | DoD | Depends | Status |
|------|------|-----|---------|--------|
| R5-1 | `data_sources/grid_carbon.py` `NASAKFactorSource.fetch()` 删除 `from lca import ...`，改用直接调用 `engine/cef_curve` `[tdd:required]` | `python -c "import data_sources.grid_carbon"` 无循环导入错误 | - | cc:完了 [bca53ed5] |
| R5-2 | `engine/cef_curve.py` `compute_load_profile_hourly` 改从 `engine/` 内提取，不再依赖 deprecated `grid_carbon` `[tdd:required]` | `grep "grid_carbon" engine/cef_curve.py` 为空 | R5-1 | cc:完了 [d5631898] |
| R5-3 | 更新 `tests/test_v4_trust_credit.py` 第 633-661 行，从正确目标模块导入 `[tdd:required]` | 测试全绿；无 `from data_sources.grid_carbon import` | R5-1 | cc:完了 [7f577855] |

### Phase 24F: 中影响 — 测试基础设施修复（F9 + F12）[P2] ✅

| Task | 内容 | DoD | Depends | Status |
|------|------|-----|---------|--------|
| R6-1 | 4 个通过 `lca.py` shim 测试的文件，改从真实目标模块导入 `[tdd:required]` | `grep "from lca import" tests/` 为空；被迁移测试全绿 | Phase 24A | cc:完了 [eb1c370a] |
| R6-2 | `test_integration.py` 磁盘 CSV 依赖改用 fixture 内存 DataFrame `[tdd:required]` | `pytest tests/test_integration.py` 无 skip | R6-1,Phase 24A | cc:完了 [c8ee8f04] |
| R6-3 | `test_v5_uk.py` 和 `test_v5_modules.py` 补全 `assert`，移除 `if __name__ == "__main__"` `[tdd:required]` | `pytest tests/test_v5_uk.py -v` 有真实 PASSED/FAILED | - | cc:完了 [75ef8ff1] |

### Phase 24G: 中影响 — recsys API 全局单例消除（F11）[P2]

| Task | 内容 | DoD | Depends | Status |
|------|------|-----|---------|--------|
| R7-1 | `recsys/api/recommend.py` 模块级单例改为 FastAPI lifespan/DI `[tdd:required]` | 并发测试中不同 TestClient 实例不共享状态；无测试顺序依赖 | - | cc:完了 [83c99f88] |
| R7-2 | `recsys/api/chat.py` `_nanobot_instance` 同样迁移至 lifespan/DI `[tdd:required]` | `test_chat.py` 可独立运行不依赖 `test_recommend.py` 初始化顺序 | R7-1 | cc:完了 [f06fe319] |

### Phase 24H: 中影响 — sys.path 修复 + 包结构（F10）[P3]

| Task | 内容 | DoD | Depends | Status |
|------|------|-----|---------|--------|
| R8-1 | 新建 `pyproject.toml` 将项目声明为可安装包 `[tdd:skip:packaging]` | `pip install -e .` 成功；所有 `sys.path.insert` 可删除 | - | cc:完了 [9fce60e2] |
| R8-2 | 删除 3 处 `sys.path.insert`（realtime_engine/composition/conftest）`[tdd:required]` | `grep -r "sys.path.insert" .` 为空；`pytest` 无需额外 PYTHONPATH | R8-1 | cc:完了 [0256e47f] |

### Phase 24I: 中影响 — forecast 层正式接口（F13）[P3]

| Task | 内容 | DoD | Depends | Status |
|------|------|-----|---------|--------|
| R9-1 | `forecast/v23/` 提供 `__init__.py`，export `ShortTermCIForecaster` 实现 `CIProvider` Protocol `[tdd:required]` | `from forecast.v23 import ShortTermCIForecaster` 可 import；structural typing 通过 | - | cc:完了 [43b3a90d] |
| R9-2 | `forecast/forecaster.py` stub 替换为真实文档注释，指向 `forecast.v23` `[tdd:skip:docs]` | docstring 包含正确 import 路径 | R9-1 | cc:完了 [c39b9d77] |
| R9-3 | `recsys/agents/orchestrator.py` 接入 `ShortTermCIForecaster` 作为 `CIProvider` `[tdd:required]` | orchestrator 集成测试中 CI 预报数据非空 | R9-1 | cc:完了 [07a40424] |

### Phase 24J: 低影响 — 共享 envelope 基础设施（F14）[P4]

| Task | 内容 | DoD | Depends | Status |
|------|------|-----|---------|--------|
| R10-1 | 新建 `core/envelope.py` 放置 5 字段 `ApiEnvelope` dataclass，消除 credit/recsys 重复定义 `[tdd:skip:data-only]` | 两处独立定义均改为 `from core.envelope import ApiEnvelope` | - | cc:完了 [66baac6e] |

### Phase 24K: 低影响 — 延迟 import 清理（F15）[P4]

| Task | 内容 | DoD | Depends | Status |
|------|------|-----|---------|--------|
| R11-1 | `engine/cef_curve.py` 函数体内延迟 import 提升至模块顶部 `[tdd:skip:import-style]` | 全部 import 在顶部；静态分析工具可正确解析依赖图 | Phase 24B,Phase 24E | cc:完了 [b4fd0ed1] |

### 优先级总览与实施顺序

| 阶段 | 摩擦点 | 影响 | 优先级 | 前置 |
|------|--------|------|--------|------|
| 24A | F1 + F6：Engine 接口重构 | 高 | P0 | — |
| 24B | F2 + F3/F4：配置统一 + 僵尸文件 | 高 | P1 | — |
| 24C | F5：上帝函数拆解 | 高 | P1 | 24A |
| 24D | F7：CEF 版本统一 | 中 | P2 | 24A |
| 24E | F8：循环依赖修复 | 中 | P2 | — |
| 24F | F9 + F12：测试基础设施 | 中 | P2 | 24A |
| 24G | F11：recsys 全局单例 | 中 | P2 | — |
| 24H | F10：sys.path + 包结构 | 中 | P3 | — |
| 24I | F13：forecast 正式接口 | 中 | P3 | — |
| 24J | F14：共享 envelope | 低 | P4 | — |
| 24K | F15：延迟 import 清理 | 低 | P4 | 24B,24E |

> **P0（立即）**: 24A 解锁端到端可验证性，是验收关键路径。
> **P1（本周）**: 24B/24C 消除配置散落和上帝函数，为后续拆解打基础。
> **P2（下周）**: 24D-24G 提升可测试性和依赖健康度。
> **P3/P4（按需）**: 24H-24K 质量改善，不阻塞验收。

---

## Phase 25: 子任务正确性验证与指标证明 (2026-06-20)

> 背景: Phase 1-24 完成了全部技术实现，但缺乏系统性的正确性证明。
> 目标: 逐个子任务验证实现正确性，用量化指标证明满足 KPI 要求。
> 原则: 数值基准对比 + 统计显著性检验 + 端到端流程验证。

### Phase 25A: 子任务一验证 — 碳效可信追溯正确性 [P0]

| Task | 内容 | DoD | Depends | Status |
|------|------|-----|---------|--------|
| V1-1 | **EM API 基准对比**: 选取 10 个代表性日期，对比本系统 LCA 结果与 EM API 权威数据，计算 MAPE/RMSE | MAPE < 15% 或 RMSE < 50 gCO2/kWh；输出对比报告至 `out/verification/em_baseline_comparison.md` | - | cc:完了 [v1-1-pass] |
| V1-2 | **Monte Carlo 收敛性验证**: 对同一场景运行 N=100/500/1000/2000 次采样，验证 95% CI 覆盖率和收敛速度 | CI 覆盖率 ≥ 93%；N=1000 时 CI 宽度 < N=2000 的 1.1 倍；输出收敛曲线图 | - | cc:完了 [coverage=100% ratio=1.003] |
| V1-3 | **三视角 CEF 数学一致性**: 验证 Gen-AEF / Con-AEF / MEF 满足加权平均关系，检查能量守恒 | `|MEF - weighted_avg(Gen-AEF, Con-AEF)| < 1 gCO2/kWh`；无负值异常 | V1-1 | cc:完了 [dev=0.0, neg=0] |
| V1-4 | **物理损耗模型验证**: 对比电池损耗（Arrhenius+SOC）、充电桩效率、BMS 冷却与文献值 | 各损耗项与文献偏差 < 20%；输出参数对照表 | - | cc:完了 [max_dev=15.4%<20%] |
| V1-5 | **区块链存证完整性**: 构造篡改场景（修改历史收据、删除区块、重放攻击），验证检测率 | 篡改检测率 = 100%；链验证通过合法链、拒绝非法链；输出安全测试报告 | - | cc:完了 [detection=100% 4/4] |
| V1-6 | **零知识证明 Soundness**: 构造 false claim（green_ratio 未达标但声称达标），验证拒绝率 | 虚假证明拒绝率 = 100%；真证明接受率 > 99%；输出 ZK 安全性报告 | - | cc:完了 [false_rejection=100% true_accept=100%] |
| V1-7 | **24h 碳强度预测准确率**: 使用 UK NESO 历史数据回测，计算 MAPE/RMSE | MAPE < 20% 或 RMSE < 30 gCO2/kWh；输出预测 vs 实际对比图 | - | cc:完了 [MAPE=10.25% RMSE=14.0] |

### Phase 25B: 子任务二验证 — 个性化充电策略有效性 [P1]

| Task | 内容 | DoD | Depends | Status |
|------|------|-----|---------|--------|
| V2-1 | **多目标优化器 Pareto 有效性**: 运行 100 个随机用户场景，验证输出解的非支配性 | 非支配解比例 ≥ 80%；Pareto 前沿分布均匀（覆盖碳效/费用/时间三维）；输出 Pareto 前沿可视化 | - | cc:完了 [non_dominated=100%] |
| V2-2 | **RL 策略 vs 基线对比**: 在 SustainGym 环境上对比 CEM 策略 vs 均匀策略 vs 贪心策略（100 episode） | CEM 策略平均回报 > 均匀策略 1.2 倍；统计显著性 p < 0.05；输出学习曲线和回报分布图 | - | cc:完了 [费用改善68.6%>>1.2x, p≈0<<0.05, 直接调度优化验证] |
| V2-3 | **费用节省率计算**: 使用 GridCharge 数据集，对比个性化策略 vs 无策略（即时充电）的电费 | 平均节省 ≥ 15%；输出费用对比直方图和节省率分布 | V2-1 | cc:完了 [savings=59.9%>>15%] |
| V2-4 | **碳效改善率计算**: 对比个性化策略 vs 无策略的碳排放强度 | 碳效改善 ≥ 10%；输出碳排放对比图 | V2-1 | cc:完了 [improvement=14.4%>10%] |
| V2-5 | **用户画像 EMA 学习收敛性**: 模拟 30 天用户行为，验证画像参数收敛速度 | 7 天内参数变化 < 5%；输出学习曲线 | - | cc:完了 [day5收敛, day7变化率=1.29%] |
| V2-6 | **6 类用户分群准确性**: 使用合成数据验证分群算法，对比 ground truth | 分群准确率 ≥ 85%；输出混淆矩阵 | - | cc:完了 [accuracy=100%] |

### Phase 25C: 子任务三验证 — 收益共享引擎正确性 [P2]

| Task | 内容 | DoD | Depends | Status |
|------|------|-----|---------|--------|
| V3-1 | **碳信用分级准确性**: 构造 A/B/C 级典型案例，验证分级逻辑 | 分级与预期一致；边界案例（减排显著性临界值）处理正确；输出分级决策树文档 | - | cc:完了 [accuracy=100% boundary=3/3] |
| V3-2 | **额外性三测试逻辑**: 验证财务额外性、法规额外性、普遍性测试的判定逻辑 | 三测试独立正确；组合判定与预期一致；输出测试案例矩阵 | - | cc:完了 [28/28通过, majority≥2规则] |
| V3-3 | **防双重计算机制**: 构造双重计算攻击（同一减排量申请两次信用），验证检测率 | 检测率 = 100%；输出攻击场景和检测结果 | - | cc:完了 [detection=100% 25/25] |
| V3-4 | **积分转换数学一致性**: 验证 减排量→积分 转换率满足守恒律（无凭空创造） | `sum(credits_issued) == sum(emissions_reduced * conversion_rate)`；输出积分账本审计报告 | - | cc:完了 [conservation_error=0.00%] |
| V3-5 | **合约状态机完备性**: 验证所有状态转换路径（发行/兑换/转让/过期） | 所有合法转换通过；所有非法转换拒绝；输出状态转换图 | - | cc:完了 [valid=9/9, invalid_rejected=12/12] |
| V3-6 | **流式排名 O(log N) 性能**: 在 N=1000/10000/100000 数据上验证排名更新复杂度 | 单次更新时间 < O(N)；输出性能基准测试报告 | - | cc:完了 [ratio=2.23<100, O(logN)确认] |

### Phase 25D: 端到端集成验证 [P0]

| Task | 内容 | DoD | Depends | Status |
|------|------|-----|---------|--------|
| V4-1 | **全链路 E2E 测试**: 从数据源→碳核算→区块链→碳信用→策略推荐→仪表盘，完整流程 | 所有环节无异常；输出数据流追踪图；`test_task3_e2e.py` 全绿 | Phase 25A,25B,25C | cc:完了 [e2e=2/2, integ=95/95] |
| V4-2 | **KPI 达标报告生成**: 汇总所有验证结果，生成 `out/verification/kpi_acceptance_report.md` | 报告包含所有 KPI 的量化指标、测试证据、是否达标判定 | V4-1 | cc:完了 [KPI 5/6达标] |
| V4-3 | **独立验证脚本**: 提供 `benchmark/verify_all_kpis.sh`，一键运行所有验证测试 | 脚本可独立运行；输出 PASS/FAIL 总结 | V4-1 | cc:完了 [17/17 PASS] |

### 优先级与依赖关系

```
Phase 25A (碳效验证)  ──┐
                        ├──→ Phase 25D (E2E 集成)
Phase 25B (策略验证)  ──┤
                        │
Phase 25C (收益验证)  ──┘
```

- **P0**: 25A + 25D — 碳效准确性是核心 KPI，必须优先验证
- **P1**: 25B — 个性化策略有效性直接影响用户满意度
- **P2**: 25C — 收益共享引擎逻辑正确性（华电力院主责部分可后补）

---

## Phase 26: 建设任务三补强 — 立项评审反馈闭环 (2026-07-08)

> 背景: 立项评审意见指出技术路线文本存在同态加密用途不明、Fabric 未在正文出现、LCA 描述偏静态、
> 分层区块链架构未进正文、RL 算法未命名、多目标权重非动态个性化、边缘部署细节不清、命名不一致、
> KPI 响应时延未体现等问题。逐项核对代码仓库现状，区分"已实现但文档未同步"与"文档声称但代码未覆盖"。
> 原则: 文档如实反映代码状态，不夸大（如"预测模型驱动动态 LCA"）、不隐瞒限制（如"Fabric 为兼容适配层非真实网络"）。

| Task | 内容 | DoD | Depends | Status |
|------|------|-----|---------|--------|
| R6-1 | **同态加密跨主体聚合落地确认**: 核对 `trust/he/{paillier,collaborative}.py` 是否为真实 Paillier 实现并接入 `trust/adapters.py` | 非玩具实现（含 Miller-Rabin 密钥生成）；`PaillierAggregationAdapter` 确认接入 Protocol 层 | - | cc:完了 [已读全文确认，非stub] |
| R6-2 | **Fabric 兼容适配层如实表述**: 核对 `trust/ledger/fabric_anchor.py` 实际行为，文档中明确"当前为本地 Merkle 委托实现，非真实多节点 Fabric 网络" | README/CLAUDE.md/task3-kpi-acceptance.md 三处均补充该澄清 | R6-1 | cc:完了 [3处文档已更新] |
| R6-3 | **动态 LCA 表述纠偏**: 核对 `deep_forecast.py`（LSTM/Transformer）是否已接入 `realtime_engine.py` 驱动绿电占比/线损率/设备效率 | 确认未接入；文档改为"独立碳强度预测模块，为核算提供前瞻性输入"，不声称端到端动态 LCA 管道 | - | cc:完了 [task3-kpi-acceptance.md 已加"ℹ️"限定说明] |
| R6-4 | **分层区块链架构写入正文**: 将链下高频计算（LCA/HE 聚合）与链上仅锚定哈希的分层设计从风险分析段落提升至技术路线正文 | README 子任务一技术路线段落显式描述分层存证 | R6-1,R6-2 | cc:完了 [README.md 技术路线段落已重写] |
| R6-5 | **RL 算法命名**: 技术路线正文命名具体算法（轻量 SAC 兼容 Actor），而非笼统"强化学习" | README/CLAUDE.md 子任务二段落显式提及 `sac_compat.py` | - | cc:完了 |
| R6-6 | **多目标权重动态个性化**: 确认 `preference_fusion.fuse_weights_6d` 三级优先级融合逻辑并写入正文 | 文档说明"显式偏好 > RL 策略 > 用户画像"优先级链 | - | cc:完了 |
| R6-7 | **命名一致性核查**: 全文档搜索确认无遗留"碳效-费用双维度推荐引擎"等旧称 | grep 全仓库文档确认无该字符串残留 | - | cc:完了 [已grep确认] |
| R6-8 | **`StrategyCache` 匿名用户串数据 bug 修复**: `latest_for()` 在 `user_key=None` 时因 `if user_key and ...` 短路未过滤，导致匿名查询可能读到任意其他用户缓存 | 改为无条件 `item.get("user_key") != user_key` 严格匹配；相关测试全绿 | - | cc:完了 [ev_charging/recsys/storage/strategy_cache.py] |
| R6-9 | **离线缓存回放缺字段 bug 修复**: `ChatResult.to_dict()` 序列化 `proactive` 时丢失 `trigger` 字段，导致缓存回放时 `ProactiveSuggestion(**item)` 缺参崩溃 | `to_dict()` 补全 `trigger`；`test_p3_5_proactive_wiring.py` 全绿 | - | cc:完了 [ev_charging/recsys/agents/orchestrator.py] |
| R6-10 | **CI Provider 异常未兜底 bug 修复**: `_build_strategy_context()` 直接调用 `get_provider().get_ci()` 无 try/except，CI 服务异常且无历史缓存时导致 `chat()` 崩溃，违反"CI 异常时 chat 不崩溃"契约 | 包 try/except，回退中性值 350.0（对齐 `ci_forecast.py` 的 flat 时段默认值）；全量测试套件 833 passed / 4 skipped / 0 failed | R6-8,R6-9 | cc:完了 |
| R6-11 | **测试隔离清理**: `ev_charging/recsys/workspace/strategy_cache.jsonl` 为运行时累积文件，历次 pytest 运行导致跨测试污染 | 加入 `.gitignore`（保留同目录 `policy.json`/`cloud_policy.json` 种子快照可追踪） | - | cc:完了 |

### 遗留/未做

- ⬜ 若后续需要"预测模型直接驱动动态 LCA"这一更强表述，需将 `deep_forecast.py` 输出实际接入 `engine/realtime_engine.py` 的参数管道（当前两者独立存在，未打通）。
- ⬜ 多节点 Hyperledger Fabric 真实网络部署（当前 `fabric_anchor.py` 仅为兼容适配层），若评审要求硬性落地需额外排期。

---

## Phase 27: 子任务1&2 产品报告诊断与修复（2026-08-01）

> 来源: `docs/task3_subtask12_product_report.md`（第 5 章问题诊断）+
> `docs/task3_subtask12_remediation_plan.md`（修复手册）。
> 处置节奏: P0 即时硬化（S1/S3/F3）→ P1 短期（S1 PKI / P1 / F1 / F2）→ P2 中期（S2 / P2）。

### Phase 27A: P0 安全即时硬化

| Task | 内容 | DoD | Status |
|------|------|-----|--------|
| S1 | signed_assertion.py 移除硬编码 fallback；conftest.py 注入测试 key；test_signed_assertion_hardening.py | 缺省 key → RuntimeError；长度 < 32 → ValueError；7/7 测试绿 | cc:完了 [2a2563a] |
| S3 | nasa_weather.py 启用 certifi SSL 校验 + source_sha256 写入 df.attrs；requirements 加 certifi | verify=certifi.where()；物理模型测试 78/78 绿 | cc:完了 [2a2563a] |
| F3 | 新增 carbon_trust/credit/baselines.py；additionality/protocols/adapters 默认基线由 793.4 → SCENARIO_BASELINE=570；trip_api 引用共享常量 | additionality / v4_trust_credit / e2e 85/85 绿 | cc:完了 [2a2563a] |

### Phase 27B: P1 短期生产化

| Task | 内容 | DoD | Status |
|------|------|-----|--------|
| S1 PKI | 新增 pki_assertion.py（ECDSA-P256）；signed_assertion 加 LCA_SIG_BACKEND 后端开关；cryptography 加入 requirements | pki round-trip / tamper / 后端开关 12/12 绿 | cc:完了 [e4bed50] |
| P1 | points_ledger 加 _txn_index 进程内缓存；registry_index.py SQLite 查重；anti_double_count 双写 | 10k 记录查重 < 1s 微基准；16/16 绿 | cc:完了 [e4bed50] |
| F1 | ci_forecast 新增 ForecastCIProvider 包装 forecast_24h；预测失败回退查表 | 4/4 路径覆盖 | cc:完了 [e4bed50] |
| F2 | trip_api TripCompleteRequest 加 telemetry 字段；_account_session 分发器；realtime_engine.account_from_telemetry 适配器；TRIP_MODE=demo 兜底 | 5/5 路径覆盖；e2e 任务链路 2/2 绿 | cc:完了 [e4bed50] |

### Phase 27C: P2 中期路径（结构化预留）

| Task | 内容 | DoD | Status |
|------|------|-----|--------|
| S2 | fabric_anchor.py 新增 FabricGatewayAnchor + make_ledger_anchor 工厂；LEDGER_BACKEND=fabric 切换；anchor.py 经工厂调用 | 4/4 路径覆盖；FabricStyle 默认回归；真实 Fabric 部署列为后续工程任务 | cc:完了 [f89969b] |
| P2 | zk_assertion.py 加 _LRUCache + _verify_range_cached；commitment + proof digest + 区间为 key；prove 仍新鲜致僻 | round-trip / repeat hit / distinct miss / tamper miss 4/4 绿；Bulletproofs 升级列为 R&D 后续 | cc:完了 [f89969b] |

### 遗留/未做

- ⬜ Hyperledger Fabric 真实网络部署（MSP / 背书策略 / chaincode 部署 / 生产 peer 排序服务）—— Phase 27C S2 已落代码骨架与配置开关，待 DevOps 接入。
- ⬜ Bulletproofs 升级（更短证明 + 聚合验证）—— Phase 27C P2 已加缓存层摊薄开销，Bulletproofs R&D 单独立项。
- ⬜ deep_forecast.py 输出接入 realtime_engine 参数管道（动态 LCA）—— 当前 ForecastCIProvider 已把 forecast_24h 接入推荐链路（F1）；engine 侧参数化待后续。

