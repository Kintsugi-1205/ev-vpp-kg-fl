# RFC: Engine 层接口重构 — 消除 CSV 耦合 + 接通 Protocol 注入

**状态**: 提案  
**日期**: 2026-06-17  
**分支**: forecast/v23-shortterm-ci  
**优先级**: 高（阻碍端到端可验证性 + KPI 验收可信度）

---

## 问题陈述

`engine/batch_engine.py` 存在两个根本性的接口缺陷：

1. **CSV 文件作为进程内通信通道**（F6）  
   `run_lca_with_dashboard()` 返回 `None`，将计算结果写入 `LCA_Result_*.csv`；  
   `api/composition.py` 第 265-270 行再读取这些 CSV 获取结果。  
   两个模块通过文件系统状态耦合，无法内存端到端、无法并发、测试需要磁盘 IO。

2. **绕过 Protocol 直接 import 具体实现**（F1）  
   `batch_engine.py` 第 35-37 行硬编码：
   ```python
   from credit.grading import grade_credit_ci_based, apply_ranking_overlay
   from credit.additionality import assess_additionality
   from credit.anti_double_count import generate_unique_credit_id, register_credit
   from trust.signed_assertion import create_green_ratio_assertion
   ```
   而 `api/composition.py` 已经精心构建了 `LcaPipelineComponents` + `create_lca_pipeline()`，  
   但 engine 完全不消费这套注入体系——Protocol/adapters 形同虚设。

**与建设任务三验收的直接关联：**
- 全链路碳效可信追溯的端到端可验证性依赖干净的内存 pipeline
- CI 评审时，测试依赖磁盘文件的 `pytest.skip` 降低代码可信度

---

## 提议方案（混合 A+C）

### 新增文件

#### `engine/contracts.py` — 纯数据契约

```python
"""Engine 层返回契约 — 纯数据，无 IO，无具体依赖。"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Optional
import pandas as pd


@dataclass(frozen=True)
class ScenarioResult:
    """单场景 LCA 结果，取代 LCA_Result_*.csv 传值。"""
    name: str
    report: pd.DataFrame          # 每 episode 聚合结果（原 CSV 内容）
    hash_chain: list[str]
    total_energy_kwh: float
    total_carbon_kg: float
    avg_intensity_g_kwh: float
    credited_kg: float
    grade_counts: dict[str, int]  # {'A': n, 'B': n, 'C': n}
    additionality_passed: int


@dataclass(frozen=True)
class BatchLcaResult:
    """多场景批运行顶层结果。"""
    scenarios: dict[str, ScenarioResult]
    accounting_date: str
    sensitivity: Optional[pd.DataFrame] = None
```

#### `engine/report_io.py` — 从引擎剥离的 IO 关注点

```python
"""展示与持久化 — 承接从 batch_engine 移除的 CSV 写入和 print 报告。"""

def write_csv_results(sr: ScenarioResult, out_dir: str = ".") -> None:
    """写 LCA_Result_{name}.csv，向后兼容旧工作流。"""
    ...

def print_console_report(sr: ScenarioResult) -> None:
    """打印中文进度/摘要报告（原 batch_engine 内的 27 处 print）。"""
    ...
```

### 修改 `engine/batch_engine.py`

**新增公开入口**（替代 `run_lca_with_dashboard`）：

```python
from credit.protocols import CreditGrader, AdditionalityAssessor, CreditRegistry
from trust.protocols import AssertionSigner, HashChainBuilder
from engine.contracts import BatchLcaResult, ScenarioResult

def run_batch_lca(
    cef_curve: pd.DataFrame,
    accounting_date: str,
    *,
    grader: CreditGrader,                    # 必传 Protocol，不 fallback
    assessor: AdditionalityAssessor,         # 必传 Protocol
    registry: CreditRegistry,               # 必传 Protocol
    chain_builder: HashChainBuilder,        # 必传 Protocol
    scenarios: Sequence[str] | None = None, # None → 全部四场景
    run_sensitivity: bool = True,
    verbose: bool = False,
) -> BatchLcaResult:                        # 返回结构化结果，不写 CSV
    ...
```

**删除** 第 35-37 行的 5 个具体 `from credit.*`/`from trust.*` import，  
改为全部通过注入的 Protocol 调用：

| 旧（硬编码） | 新（注入） |
|---|---|
| `grade_credit_ci_based(...)` | `grader.grade(...)` |
| `apply_ranking_overlay(...)` | `grader.apply_ranking_overlay(...)` |
| `assess_additionality(...)` | `assessor.assess(...)` |
| `generate_unique_credit_id(...)` | `registry.generate_id(...)` |
| `register_credit(...)` | `registry.register(...)` |
| `create_green_ratio_assertion(...)` | （移回 composition root，engine 不签名） |

**保留向后兼容 shim**（一个迁移周期）：
```python
def run_lca_with_dashboard(cef_curve, accounting_date):
    """Deprecated: use run_batch_lca(). Will be removed in v6.0."""
    import warnings
    warnings.warn("run_lca_with_dashboard is deprecated", DeprecationWarning, stacklevel=2)
    pipeline = _get_default_pipeline()
    result = run_batch_lca(cef_curve, accounting_date,
                           grader=pipeline.grader, ...)
    for sr in result.scenarios.values():
        write_csv_results(sr)   # 保持旧行为
    return None
```

### 修改 `api/composition.py`

删除第 259-292 行（调用 + 读 CSV），替换为：

```python
from engine.batch_engine import run_batch_lca

batch = run_batch_lca(
    cef_curve,
    accounting_date,
    grader=pipeline.grader,
    assessor=pipeline.assessor,
    registry=pipeline.registry,
    chain_builder=pipeline.chain_builder,
    scenarios=scenarios,
)

all_results = {name: sr.report for name, sr in batch.scenarios.items()}
# assertions 来自 pipeline.signer（仍在 composition root 做）
```

### 修改 `lca_6.py` / `lca_12.py`

```python
from engine.batch_engine import run_batch_lca
from engine.report_io import write_csv_results, print_console_report

result = run_batch_lca(cef_curve, date,
                       grader=..., assessor=..., registry=..., chain_builder=...,
                       verbose=False)
for sr in result.scenarios.values():
    print_console_report(sr)   # 恢复终端输出
    write_csv_results(sr)      # 恢复 CSV 落盘
```

---

## 不在本 RFC 范围内

以下摩擦点在本次重构中**不动**（避免改动面过大）：

- F7: cef_curve.py v4/v5 两套 CEF 函数并存
- F3/F4: realtime_source.py 僵尸大文件
- F9: 测试通过 lca.py shim 间接测试
- B 方案的 Sink/Observer 抽象（当前无第二个实现者）

---

## 实施顺序

1. 新建 `engine/contracts.py`（无破坏性变更，只添加类型）
2. 新建 `engine/report_io.py`（从 batch_engine 提取 IO 逻辑）
3. 修改 `engine/batch_engine.py`：添加 `run_batch_lca` + 删 import + 添 shim
4. 修改 `api/composition.py`：切换调用 + 删 read_csv 往返
5. 修改 `lca_6.py` / `lca_12.py`：改用新入口
6. 更新测试：新增对 `run_batch_lca` 的内存端到端测试（无磁盘依赖）
7. 确认所有现有测试通过后，标记 `run_lca_with_dashboard` deprecated

---

## 预期收益

| 指标 | 重构前 | 重构后 |
|------|--------|--------|
| engine → credit/trust 具体 import | 5 处 | 0 处 |
| 测试需要磁盘 IO | 是（read_csv） | 否（内存 DataFrame） |
| 并发场景计算安全 | 否（CSV 文件名冲突） | 是 |
| LcaPipelineComponents 注入被消费 | 否（engine 绕过） | 是 |
| Protocol 可替换（合规变体、测试 mock） | 否 | 是 |
