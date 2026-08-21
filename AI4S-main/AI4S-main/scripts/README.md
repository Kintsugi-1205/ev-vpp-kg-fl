# `scripts/` 与 `benchmark/` 职责分工（C10）

> 两目录都是 Python 入口，但用途严格区分。

## `scripts/` — CLI 入口（运行用）

面向**用户 / 运维 / 演示**的命令行工具，与生产服务直接相关。

| 类别 | 文件 | 用途 |
|---|---|---|
| **服务入口** | `carbon_api_server.py` | 碳积分 API 服务（端口 8080，FastAPI + uvicorn） |
| | `mock_sglang_server.py` | sglang 本地 mock（macOS 开发用，端口 30000） |
| **LCA 批处理** | `lca_6.py` / `lca_12.py` | 6 月 / 12 月电力数据批处理 LCA |
| | `run_uk_lca.py` | UK 数据集 LCA 管道 |
| **训练** | `train_uk_forward_models.py` | UK 7 天 CI 预测模型训练 |
| | `train_gridcharge_emission_model.py` | GridCharge 排放模型训练 |
| | `train_uk_model.py` | UK 24h CI 模型训练 |
| **评估** | `evaluate_uk_forward_scheme*.py` | UK 前瞻预测方案评估 |
| | `verify_cef_consistency.py` / `verify_clustering_accuracy.py` | CEF/聚类一致性 |
| **数据集构建** | `build_carbon_green_cert_dataset.py` | 碳绿证数据集 |
| | `generate_gridcharge_emission_labels.py` | GridCharge 标签生成 |
| **演示** | `demo_personalization.py` | 个性化推荐 demo |
| | `sglang_full_flow_demo.py` | sglang 全链路 demo |
| | `mock_sglang_server.py` | mock 推理服务 |
| **部署辅助** | `install_nanobot_workspace.sh` | nanobot workspace 装载 |

调用约定：
- `scripts/` 内的脚本可以 `import carbon_trust/` + `import ev_charging/` + `import infrastructure/`
- `scripts/` 内的脚本**不应**互相 import（避免循环）
- 长期选项：复杂的训练 / 评估脚本可考虑移到 `tools/` 或 `pipelines/` 子目录

## `benchmark/` — KPI 验证（结项用）

面向**结项验收 / CI 回归**的 PASS/FAIL 验证脚本，每个对应一项或多项考核指标。

| 类别 | 文件 | 验证指标 |
|---|---|---|
| **碳核算准确性** | `verify_em_baseline.py` | CEF 模型 vs ElectricityMap 基准 |
| | `verify_mc_convergence.py` | Monte Carlo N=1000 收敛性 |
| | `verify_forecast_accuracy.py` | 24h CI 预测精度 |
| | `verify_shap_explainability.py` | SHAP 可解释性误差 |
| **信任层** | `verify_blockchain_security.py` | Merkle 块账本篡改检测 |
| | `verify_zk_soundness.py` | ZK 范围证明 soundness |
| **碳信用** | `verify_credit_grading.py` | A/B/C 分级正确性 |
| | `verify_double_counting_v3.py` | 防双重计算 |
| | `verify_points_conservation.py` | 积分数学守恒 |
| **推荐 / RL** | `verify_pareto_validity.py` | Pareto 非支配解 |
| | `verify_ema_convergence.py` | EMA 学习收敛 |
| | `benchmark/verify_co2_reduction.py` | CO₂ 减排提升（正式生产链路） |
| | `benchmark/verify_cost_savings.py` | 费用节约率（legacy 对照，非正式验收） |
| | `benchmark/verify_carbon_improvement.py` | CO₂ 减排（legacy 对照，非正式验收） |
| | `verify_rl_baseline.py` | RL vs 基线 |
| **性能微基准** | `perf_micro_bench.py` | per-module time + memory |
| **测试密钥** | `_bootstrap.py` | 测试密钥统一注入（C7） |

调用约定：
- `benchmark/` 内的脚本独立运行（不经 pytest），自 `_bootstrap.py` 注入测试密钥
- 一键运行：`bash benchmark/verify_all_kpis.sh`（19 项 KPI + 5 个 pytest 套件）
- 输出固定：`out/verification/*.md`（已被 .gitignore 排除，可重生）

## 边界原则

| 操作 | `scripts/` | `benchmark/` |
|---|---|---|
| 输出形态 | 服务运行 / 数据产物 / 训练模型 | PASS/FAIL + Markdown 报告 |
| 退出码 | 0 = 成功（业务） | 0 = PASS（指标达标） |
| 跑频率 | 按需（生产 / 演示） | 每次提交 / 结项验收 |
| 是否进 CI | 通常否（除非 e2e） | 是（`verify_all_kpis.sh` 可作 CI 门控） |
| 是否依赖外部数据 | 是（GridCharge / UK NESO / NASA） | 是（同左，但用固定快照保证可重现） |

## 历史不一致（已整改）

- ❌ `scripts/lca_validate.py`（已删，DEPRECATED V4 工具）
- ✅ `benchmark/rl_baseline_comparison.py` → `verify_rl_baseline.py`（C2 重命名）
- ✅ `benchmark/v*_*.py` 全部统一为 `verify_*.py`（C2 重命名）

参见 [`STARTUP.md`](../STARTUP.md) 第 7 章「端到端验证」与 [`docs/task3_subtask12_benchmark_report.md`](../docs/task3_subtask12_benchmark_report.md)。
