# Benchmark — KPI 指标验证套件（调用层）

本目录**只保留调用逻辑**：参数解析、服务实例化（依赖注入）、结果展示。
所有核心业务逻辑已重构迁移到生产模块：

- **`carbon_trust/`** — 碳排放信托业务逻辑与数据处理
- **`ev_charging/`** — 电动车充电调度、状态管理与优化算法
- **`infrastructure/`** — 基础设施部署、配置管理和系统集成

## 架构总览

```
benchmark/                  ← 纯调用层（薄脚本 + DI 容器）
├── di_container.py         ← 依赖注入容器（生产服务工厂）
├── fetch_real_datasets.py  ← 调用 infrastructure.data_sources.dataset_fetcher
├── preprocess_real_datasets.py ← 调用 infrastructure.data_sources.dataset_preprocessor
├── run_real_e2e.py         ← 调用 infrastructure.core.real_pipeline_service
├── verify_*.py (10个)       ← 调用各生产服务并展示结果
└── run_full_test_suite.sh  ← 统一入口

carbon_trust/               ← 生产模块：碳排放信托
├── engine/
│   ├── pipeline_metrics.py       # 回归/碳排/费用指标
│   ├── ridge_forecast.py         # NumPy Ridge 碳强度预测模型
│   ├── scheduling_service.py     # 碳调度与费用评估
│   └── lca_accuracy_service.py   # LCA 准确率评估（审批A4/A5/A6）
├── trust/
│   ├── traceability_service.py   # 12字段溯源完整度（审批A1/A2/A3）
│   ├── ledger/fabric_testnet_service.py  # 2组织Fabric测试网络（审批A7/A8/A9）
│   └── he/dkg_aggregation_service.py     # 3主体DKG同态聚合（审批A10/A11）
└── credit/points/points_audit_service.py # 积分分级换算守恒审计（审批A13）

ev_charging/                ← 生产模块：电动车充电调度与优化
├── recsys/rl/training_service.py        # CEM+PPO/SAC双轨RL（审批B1/B2/B3）
├── recsys/scheduling/co2_reduction_service.py  # CO₂减排评估（审批B8/B11/B12）
├── recsys/serving/dispatch_benchmark_service.py # 20桩10节点压测（审批B14-B17）
└── recsys/modal/multimodal_service.py   # 多模态验证（审批B20-B22）

infrastructure/             ← 生产模块：部署与系统集成
├── data_sources/
│   ├── dataset_fetcher.py        # GridCharge/NESO/NASA 数据拉取
│   └── dataset_preprocessor.py   # 会话清洗与统一表构建
└── core/
    ├── real_pipeline_service.py     # 全链路编排
    └── platform_acceptance_service.py  # 平台验收（审批B23/B25）
```

## 一键运行正式 KPI 检查

```bash
bash benchmark/verify_all_kpis.sh
```

> `verify_carbon_improvement.py` and `verify_cost_savings.py` are legacy
> comparison scripts and are not formal acceptance entry points. The formal
> CO₂ acceptance entry point is `verify_co2_reduction.py`, which calls the
> production `Co2ReductionService` → `RecoDispatcher` → personalized strategy
> → `PolicyRuleEngine` chain.

To audit benchmark-to-production binding:

```bash
PYTHONPATH=. python3 benchmark/verify_benchmark_production_binding.py
```

`verify_pareto_validity.py`, `verify_rl_baseline.py`, and
`perf_micro_bench.py` are diagnostic/property/performance checks. They may
instantiate production primitives directly, but are not formal product KPI
acceptance entry points and are intentionally excluded from the one-shot
acceptance command.

## 运行子任务一、二全指标验证（10项）

```bash
PYTHONPATH=. /tmp/ai4s-venv/bin/python benchmark/verify_all_subtask_metrics.py
```

或单独运行：

```bash
PYTHONPATH=. /tmp/ai4s-venv/bin/python benchmark/verify_traceability_coverage.py   # S1-1
PYTHONPATH=. /tmp/ai4s-venv/bin/python benchmark/verify_lca_accuracy.py            # S1-2
PYTHONPATH=. /tmp/ai4s-venv/bin/python benchmark/verify_fabric_network.py          # S1-3
PYTHONPATH=. /tmp/ai4s-venv/bin/python benchmark/verify_he_aggregation.py          # S1-4
PYTHONPATH=. /tmp/ai4s-venv/bin/python benchmark/verify_points_grade_audit.py      # S1-5
PYTHONPATH=. /tmp/ai4s-venv/bin/python benchmark/verify_rl_training.py             # S2-1
PYTHONPATH=. /tmp/ai4s-venv/bin/python benchmark/verify_co2_reduction.py           # S2-4
PYTHONPATH=. /tmp/ai4s-venv/bin/python benchmark/verify_dispatch_benchmark.py      # S2-5
PYTHONPATH=. /tmp/ai4s-venv/bin/python benchmark/verify_multimodal.py              # S2-7
PYTHONPATH=. /tmp/ai4s-venv/bin/python benchmark/verify_platform_acceptance.py     # S2-8
```

## 真实数据全链路

```bash
# 完整流程（含下载）
PYTHONPATH=. /tmp/ai4s-venv/bin/python benchmark/run_real_e2e.py --max-files 3 --threads 8

# 仅重跑清洗/模型/指标（已下载）
PYTHONPATH=. /tmp/ai4s-venv/bin/python benchmark/run_real_e2e.py --skip-download --threads 8
```

结果目录：`out/real_pipeline/`。

## 单元测试

生产模块均配套单元测试：

```bash
PYTHONPATH=. /tmp/ai4s-venv/bin/python -m pytest tests/test_pipeline_metrics.py \
  tests/test_ridge_forecast.py tests/test_traceability_service.py \
  tests/test_lca_accuracy_service.py tests/test_fabric_testnet_service.py \
  tests/test_dkg_aggregation_service.py tests/test_points_audit_service.py \
  tests/test_rl_training_service.py tests/test_co2_reduction_service.py \
  tests/test_dispatch_benchmark_service.py tests/test_multimodal_service.py \
  tests/test_platform_acceptance_service.py -q
```

## 维护约定

- 新增指标验证脚本请放入本目录，并在 `verify_all_kpis.sh` 或 `verify_all_subtask_metrics.py` 中追加；
- **benchmark 不写业务逻辑**：逻辑必须放入 `carbon_trust/`、`ev_charging/`、`infrastructure/`；
- 服务通过 `DiContainer` 依赖注入创建，便于单测替换；
- 脚本以"所在目录上一级"定位项目根；
- 每个脚本须独立可运行，退出码 0/1 表示 PASS/FAIL；
- 真实数据脚本必须保存来源 URL、抓取时间、SHA-256 和处理后数据清单；
- 不能用模拟数据替代真实数据验收，缺少真实数据时应明确报告为不可评估。
