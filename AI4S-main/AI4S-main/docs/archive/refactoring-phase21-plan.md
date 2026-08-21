# Phase 21 代码仓库重构方案

> **状态 (2026-06-16): R1 完成（Protocol 依赖注入 + composition root）；R2–R6 未执行。**
> 按建设任务三（个性化充电策略推送引擎）视角重构代码仓库
> 作成日: 2026-06-13

---

## 目录

1. [现状分析](#1-现状分析)
2. [目标目录结构](#2-目标目录结构)
3. [解耦策略](#3-解耦策略)
4. [目标依赖图](#4-目标依赖图)
5. [实施步骤](#5-实施步骤)
6. [文档重构方案](#6-文档重构方案)

---

## 1. 现状分析

### 1.1 当前模块依赖图（问题标注）

```
                        config/constants.py
                              ↑
         ┌────────────────────┼─────────────────────┐
         │                    │                      │
         ↓                    ↓                      ↓
    engine/physics      credit/*                trust/*
    engine/monte_carlo  (纯逻辑, 无外部依赖)    (纯逻辑, 无外部依赖)
    engine/sensitivity        ↑                      ↑
    engine/cef_curve          │                      │
         │                    │                      │
         ↓                    │                      │
    engine/batch_engine ──────┘──────────────────────┘  ← 菱形依赖!
    engine/realtime_engine ───┘──────────────────────┘  ← 菱形依赖!
         │
         ↓
    api/core.py ──→ engine/* + credit/* + trust/* + data_sources/*  ← 上帝入口!
         │
         ↓
    data_sources/grid_carbon.py ──→ `from lca import ...`  ← 断裂引用!
```

### 1.2 四个菱形依赖热点

| 被依赖模块 | 依赖方 | 问题 |
|-----------|--------|------|
| `credit.grading` | engine/batch, engine/realtime, api/core | engine 不应直接知道 credit |
| `credit.additionality` | engine/batch, engine/realtime, api/core | 同上 |
| `credit.anti_double_count` | engine/batch, engine/realtime, api/core | 同上 |
| `trust.signed_assertion` | engine/batch, engine/realtime, api/core | 同上 |

### 1.3 各模块耦合度评估

| 模块 | 内部耦合 | 外部依赖 | 健康度 |
|------|---------|---------|--------|
| **recsys/** | 自包含, Protocol 注入 | 无 engine/credit/trust import | ✅ 优秀 |
| **forecast/** | 仅内部 v23/ 依赖 | 无外部模块 import | ✅ 优秀 |
| **credit/** | 纯逻辑, 无外部 deps | sortedcontainers only | ✅ 良好 |
| **trust/** | 仅 verify→manifest | 无外部模块 import | ✅ 良好 |
| **config/** | 纯数据 | 无 | ✅ 优秀 |
| **engine/** | 物理模型纯净, 但 batch/realtime 越界 | 直接 import credit + trust | ⚠️ 需拆分 |
| **data_sources/** | 内部互引, grid_carbon 断裂引用 | nasa_weather 被 scripts/ 直引 | ⚠️ 需清理 |
| **api/** | 上帝入口, 导入一切 | 所有子系统 | ❌ 需重构 |

---

## 2. 目标目录结构

### 2.1 组织原则

```
🎯 PRODUCT (recsys/)  ←→  🔧 INFRASTRUCTURE (carbon, credit, trust, data, forecast)
         ↑
    🚪 GATEWAY (api/)  ←  组合装配层，连接 product + infrastructure
```

建设任务三的核心产品是**个性化充电策略推送引擎**。recsys/ 已经是这个产品的完整实现。其他模块（engine/credit/trust/data_sources/forecast）都是支撑这个产品的基础设施。

### 2.2 目标目录

```
AI4S/
├── recsys/                        # 🎯 PRODUCT: 个性化充电策略推送引擎
│   ├── config/recsys.yaml         #    电价表、权重、sglang URL
│   ├── tariff.py                  #    分时电价模型
│   ├── station.py                 #    充电站数据模型
│   ├── ci_forecast.py             #    CIProvider Protocol — 唯一注入点
│   ├── optimizer.py               #    多目标优化器 (cost + carbon Pareto)
│   ├── tools/registry.py          #    LLM function calling 工具注册
│   ├── agents/                    #    Layer 2 LLM 智能体
│   │   ├── orchestrator.py        #      nanobot 编排
│   │   ├── intent_parser.py       #      多约束意图理解
│   │   ├── narrator.py            #      跨域推理叙事 + GroundingValidator
│   │   ├── proactive.py           #      主动洞察引擎
│   │   └── memory.py              #      多轮对话 + 偏好提取
│   ├── serving/                   #    sglang 推理服务
│   │   ├── llm_client.py          #      OpenAI 兼容客户端
│   │   └── sglang_server.py       #      sglang 进程管理
│   ├── modal/                     #    多模态交互
│   │   ├── asr.py                 #      语音输入 (faster-whisper)
│   │   ├── tts.py                 #      语音输出 (edge-tts)
│   │   └── ar_payload.py          #      AR 导航合约
│   ├── api/                       #    FastAPI 端点
│   │   ├── recommend.py           #      POST /recommend (Layer 1)
│   │   ├── chat.py                #      POST /chat (Layer 2 LLM)
│   │   └── voice.py               #      POST /voice (语音端到端)
│   └── tests/                     #    recsys 专属测试
│
├── carbon/                        # 🔧 INFRASTRUCTURE: 碳核算引擎 (从 engine/ 重构)
│   ├── __init__.py                #    公共 API: run_batch_lca(), RealtimeLCAEngine
│   ├── physics/                   #    纯物理模型 (零业务依赖)
│   │   ├── __init__.py
│   │   ├── models.py              #      ← engine/physical_models.py
│   │   ├── monte_carlo.py         #      ← engine/monte_carlo.py
│   │   ├── sensitivity.py         #      ← engine/sensitivity.py
│   │   └── uk_models.py           #      ← engine/uk_physical_models.py
│   ├── cef/                       #    CEF 曲线生成
│   │   ├── __init__.py
│   │   ├── curve.py               #      ← engine/cef_curve.py
│   │   └── corrector.py           #      ← engine/carbon_corrector.py
│   ├── ml/                        #    ML 碳模型 (可选依赖: sklearn, torch)
│   │   ├── __init__.py
│   │   ├── carbon_model.py        #      ← engine/carbon_model.py
│   │   ├── feature_builder.py     #      ← engine/feature_builder.py
│   │   └── deep_forecast.py       #      ← engine/deep_forecast.py
│   └── pipeline/                  #    核算流水线 (通过 Protocol 注入 credit/trust)
│       ├── __init__.py
│       ├── batch.py               #      ← engine/batch_engine.py (重构: Protocol 注入)
│       └── realtime.py            #      ← engine/realtime_engine.py (重构: Protocol 注入)
│
├── credit/                        # 🔧 INFRASTRUCTURE: 碳信用分级
│   ├── __init__.py                #    re-export 保持向后兼容
│   ├── protocols.py               #    🆕 Protocol 定义
│   ├── grading.py                 #    grid-average + ranking 分级
│   ├── additionality.py           #    三测试额外性评估
│   ├── anti_double_count.py       #    防双重计算注册
│   └── streaming_ranker.py        #    O(log N) 流式排名
│
├── trust/                         # 🔧 INFRASTRUCTURE: 可信计算层
│   ├── __init__.py                #    re-export 保持向后兼容
│   ├── protocols.py               #    🆕 Protocol 定义
│   ├── manifest.py                #    InputManifest 数据溯源
│   ├── receipt.py                 #    CalculationReceipt 计算审计
│   ├── signed_assertion.py        #    HMAC-SHA256 签署断言
│   ├── hash_chain.py              #    SHA-256 哈希链
│   └── verify.py                  #    独立验证脚本
│
├── data_sources/                  # 🔧 INFRASTRUCTURE: 数据源适配
│   ├── __init__.py
│   ├── protocols.py               #    🆕 CarbonDataProvider Protocol
│   ├── realtime_source.py         #    V5 主力: EM API v3/v4
│   ├── degradation_chain.py       #    三级降级链
│   ├── nasa_weather.py            #    NASA POWER 天气数据
│   ├── em_data_replacer.py        #    EM 数据替换
│   ├── grid_carbon.py             #    ⚠️ DEPRECATED 适配器 (仅 re-export)
│   ├── uk_grid_carbon.py          #    UK 特定数据源
│   ├── uk_data_loader.py          #    UK 数据加载
│   └── uk_dataset_builder.py      #    UK 数据集构建
│
├── forecast/                      # 🔧 INFRASTRUCTURE: 碳强度预测 (不动)
│   ├── v23/                       #    最新预测模型
│   └── validate_*.py              #    历史验证脚本
│
├── api/                           # 🚪 GATEWAY: 组合装配层
│   ├── __init__.py
│   ├── composition.py             #    🆕 依赖注入装配 (composition root)
│   ├── v4_compat.py               #    ← api/core.py (重命名, 保持旧接口)
│   └── v5_core.py                 #    V5 统一入口
│
├── config/                        # ⚙️ SHARED: 全局常量
│   └── constants.py               #    物理常数 + 场景配置 (不动)
│
├── scripts/                       # 📜 SCRIPTS: 独立脚本
│   ├── lca_6.py
│   ├── lca_12.py
│   ├── lca_validate.py
│   ├── run_uk_lca.py
│   └── train_uk_model.py
│
└── tests/                         # 🧪 TESTS: 全局测试
    ├── test_recsys_*.py
    ├── test_physical_models.py
    ├── test_v4_trust_credit.py
    ├── test_v5_modules.py
    └── ...
```

### 2.3 关键变更说明

| 变更 | 原路径 | 新路径 | 原因 |
|------|--------|--------|------|
| engine/ → carbon/ | `engine/` | `carbon/` | 名称更精确反映职责 |
| 物理模型子包 | `engine/physical_models.py` 等 | `carbon/physics/` | 隔离纯计算，零业务依赖 |
| CEF 子包 | `engine/cef_curve.py` | `carbon/cef/` | CEF 生成是独立关注点 |
| ML 子包 | `engine/carbon_model.py` 等 | `carbon/ml/` | 可选依赖（sklearn/torch）隔离 |
| Pipeline 子包 | `engine/batch_engine.py` 等 | `carbon/pipeline/` | 流水线编排，Protocol 注入 |
| api/core.py | `api/core.py` | `api/v4_compat.py` | 重命名，明确是兼容层 |
| 新增组合层 | — | `api/composition.py` | 依赖注入装配点 |
| 新增 Protocol | — | `credit/protocols.py` 等 | 接口契约定义 |
| grid_carbon.py | 有断裂 `from lca` | 纯适配器 re-export | 修复断裂引用 |

---

## 3. 解耦策略

### 3.1 核心解耦: engine → credit/trust（Protocol 注入）

#### 问题

`engine/batch_engine.py` 和 `engine/realtime_engine.py` 直接 import 了 credit 和 trust 的实现：

```python
# engine/batch_engine.py (当前)
from credit.grading import grade_credit_ci_based, apply_ranking_overlay
from credit.additionality import assess_additionality
from credit.anti_double_count import generate_unique_credit_id, register_credit
from trust.hash_chain import build_hash_chain
from trust.signed_assertion import create_green_ratio_assertion
```

这意味着 engine/ 同时承担了"物理碳核算"和"碳信用核发"两个职责。

#### 解法: 定义 Protocol，依赖反转

**Step 1: 在 `credit/protocols.py` 定义 Protocol**

```python
# credit/protocols.py
from typing import Protocol, runtime_checkable
from dataclasses import dataclass

@dataclass(frozen=True)
class GradeInput:
    """credit grading 的输入契约"""
    saved_kg: float
    mc_ci_low: float
    mc_ci_high: float
    coal_baseline_intensity: float
    mc_saved_ci_low: float
    mc_saved_ci_high: float
    grading_baseline: float

@dataclass(frozen=True)
class GradeResult:
    grade: str          # "A" / "B" / "C"
    factor: float       # 1.0 / 0.7 / 0.3
    credited_kg: float
    ci_width_ratio: float

@dataclass(frozen=True)
class AdditionalityInput:
    green_ratio: float
    avg_carbon_intensity: float
    baseline_intensity: float
    scenario_avg_intensity: float
    is_vpp_scheduled: bool = True

@dataclass(frozen=True)
class AdditionalityResult:
    is_additional: bool
    score: int          # 0-3

@dataclass(frozen=True)
class CreditRecord:
    credit_id: str
    episode_id: int
    scenario: str
    credited_kg: float
    grade: str

@runtime_checkable
class CreditGrader(Protocol):
    """碳积分分级器 Protocol"""
    def grade(self, input: GradeInput) -> GradeResult: ...
    def apply_ranking_overlay(
        self, intensities: list[float], grades: list[str], factors: list[float]
    ) -> tuple[list[str], list[float]]: ...

@runtime_checkable
class AdditionalityAssessor(Protocol):
    """额外性评估器 Protocol"""
    def assess(self, input: AdditionalityInput) -> AdditionalityResult: ...

@runtime_checkable
class CreditRegistry(Protocol):
    """碳信用注册表 Protocol (防双重计算)"""
    def generate_id(self, episode_id: int, scenario: str, date: str, region: str = "") -> CreditRecord: ...
    def register(self, record: CreditRecord) -> None: ...
    def check_duplicate(self, credit_id: str) -> bool: ...
```

**Step 2: 在 `trust/protocols.py` 定义 Protocol**

```python
# trust/protocols.py
from typing import Protocol, runtime_checkable
from dataclasses import dataclass

@dataclass(frozen=True)
class AssertionInput:
    green_ratio: float
    threshold: float
    episode_id: int
    accounting_date: str

@dataclass(frozen=True)
class AssertionResult:
    statement: str
    can_prove: bool
    evidence_hash: str
    signature: str
    signed_at: str

@runtime_checkable
class AssertionSigner(Protocol):
    """签署断言 Protocol"""
    def sign(self, input: AssertionInput) -> AssertionResult: ...

@runtime_checkable
class HashChainBuilder(Protocol):
    """哈希链构建 Protocol"""
    def build(self, episodes: list[dict], accounting_date: str) -> list[str]: ...

@runtime_checkable
class ManifestTracker(Protocol):
    """数据溯源追踪 Protocol"""
    def add_source(self, entry: dict) -> None: ...
    def compute_hash(self) -> str: ...
    def to_json(self) -> str: ...
```

**Step 3: 创建适配器（Adapter）**

```python
# credit/adapters.py — 将现有实现适配到 Protocol
from credit.grading import grade_credit_ci_based, apply_ranking_overlay, CreditGradeResult
from credit.additionality import assess_additionality as _assess
from credit.anti_double_count import generate_unique_credit_id, register_credit
from credit.protocols import (
    CreditGrader, AdditionalityAssessor, CreditRegistry,
    GradeInput, GradeResult, AdditionalityInput, AdditionalityResult, CreditRecord,
)


class GradingAdapter:
    """适配 credit.grading 到 CreditGrader Protocol"""
    def grade(self, input: GradeInput) -> GradeResult:
        result = grade_credit_ci_based(
            saved_kg=input.saved_kg,
            mc_ci_low=input.mc_ci_low,
            mc_ci_high=input.mc_ci_high,
            coal_baseline_intensity=input.coal_baseline_intensity,
            mc_saved_ci_low=input.mc_saved_ci_low,
            mc_saved_ci_high=input.mc_saved_ci_high,
            grading_baseline=input.grading_baseline,
        )
        return GradeResult(
            grade=result.grade,
            factor=result.factor,
            credited_kg=result.credited_kg,
            ci_width_ratio=result.ci_width_ratio,
        )

    def apply_ranking_overlay(
        self, intensities: list[float], grades: list[str], factors: list[float]
    ) -> tuple[list[str], list[float]]:
        return apply_ranking_overlay(intensities, grades, factors)


class AdditionalityAdapter:
    """适配 credit.additionality 到 AdditionalityAssessor Protocol"""
    def assess(self, input: AdditionalityInput) -> AdditionalityResult:
        result = _assess(
            green_ratio=input.green_ratio,
            avg_carbon_intensity=input.avg_carbon_intensity,
            baseline_intensity=input.baseline_intensity,
            scenario_avg_intensity=input.scenario_avg_intensity,
            is_vpp_scheduled=input.is_vpp_scheduled,
        )
        return AdditionalityResult(
            is_additional=result.is_additional,
            score=result.score,
        )


class RegistryAdapter:
    """适配 credit.anti_double_count 到 CreditRegistry Protocol"""
    def generate_id(self, episode_id: int, scenario: str, date: str, region: str = "") -> CreditRecord:
        record = generate_unique_credit_id(
            episode_id=episode_id, scenario=scenario,
            accounting_date=date, grid_region=region,
        )
        return CreditRecord(
            credit_id=record.credit_id,
            episode_id=record.episode_id,
            scenario=scenario,
            credited_kg=0.0,
            grade="",
        )

    def register(self, record: CreditRecord) -> None:
        from credit.anti_double_count import register_credit as _reg
        # Convert back to the original CreditRecord type for the implementation
        from credit.anti_double_count import CreditRecord as OrigRecord
        orig = OrigRecord(
            credit_id=record.credit_id,
            episode_id=record.episode_id,
            scenario=record.scenario,
            accounting_date="",
            grid_region="",
        )
        orig.credited_kg = record.credited_kg
        orig.grade = record.grade
        _reg(orig)

    def check_duplicate(self, credit_id: str) -> bool:
        from credit.anti_double_count import check_duplicate
        return check_duplicate(credit_id)
```

**Step 4: 重构 `carbon/pipeline/batch.py`（原 batch_engine.py）**

```python
# carbon/pipeline/batch.py — 重构后
from credit.protocols import CreditGrader, AdditionalityAssessor, CreditRegistry
from trust.protocols import AssertionSigner, HashChainBuilder

def run_lca_with_dashboard(
    df_cef: pd.DataFrame,
    accounting_date: str = "",
    *,
    grader: CreditGrader,                    # Protocol 注入
    assessor: AdditionalityAssessor,          # Protocol 注入
    registry: CreditRegistry,                 # Protocol 注入
    signer: AssertionSigner,                  # Protocol 注入
    hash_chain_builder: HashChainBuilder,     # Protocol 注入
) -> None:
    """Run v4 multi-perspective LCA — 不再直接 import credit/trust"""
    # ... 物理核算部分不变 ...

    # 使用 Protocol 注入代替直接 import
    credit = grader.grade(GradeInput(...))
    add_result = assessor.assess(AdditionalityInput(...))
    if credit.credited_kg > 0:
        record = registry.generate_id(episode_id, scenario, accounting_date)
        registry.register(record)
```

**Step 5: 在 `api/composition.py` 装配**

```python
# api/composition.py — 组合根 (Composition Root)
from credit.adapters import GradingAdapter, AdditionalityAdapter, RegistryAdapter
from trust.adapters import SigningAdapter, HashChainAdapter
from carbon.pipeline.batch import run_lca_with_dashboard

def create_lca_pipeline():
    """装配完整的 LCA 流水线"""
    return lambda df_cef, date: run_lca_with_dashboard(
        df_cef, date,
        grader=GradingAdapter(),
        assessor=AdditionalityAdapter(),
        registry=RegistryAdapter(),
        signer=SigningAdapter(),
        hash_chain_builder=HashChainAdapter(),
    )
```

### 3.2 解耦 api/core.py（上帝入口拆分）

**当前**: api/core.py 导入 engine + credit + trust + data_sources，是一个全知全能的入口。

**目标**: api/core.py 变为薄层，只做装配和转发。

```python
# api/v4_compat.py (重命名自 core.py)
from api.composition import create_lca_pipeline, create_trust_pipeline

def run_lca_accounting(
    accounting_date: str,
    power_data: dict,
    grid_region: str = "cn-east-shanghai",
    scenarios: list[str] | None = None,
    save_trust_artifacts: bool = True,
    trust_dir: str = "trust/artifacts",
) -> dict:
    """V4 兼容入口 — 委托给装配好的流水线"""
    pipeline = create_lca_pipeline()
    trust = create_trust_pipeline()

    # 1. 数据溯源 (trust)
    manifest = trust.create_manifest(accounting_date, grid_region)
    # 2. CEF 曲线 (carbon)
    cef_curve = pipeline.generate_cef(power_data, accounting_date)
    # 3. LCA 核算 + 信用 + 签署 (carbon + credit + trust)
    results = pipeline.run_batch(cef_curve, accounting_date)
    # 4. 保存产物 (trust)
    if save_trust_artifacts:
        trust.save_artifacts(manifest, results, trust_dir)
    return results
```

### 3.3 修复 data_sources/grid_carbon.py 断裂引用

**当前**: `NASAKFactorSource.fetch()` 中有 `from lca import fetch_nasa_weather, generate_dynamic_carbon_curve`，但 `lca` 模块不存在。

**修复方案**:

```python
# data_sources/grid_carbon.py — 修复后
class NASAKFactorSource:
    def fetch(self, year, month, day, **kwargs):
        # 修复: 使用正确的模块路径
        from data_sources.nasa_weather import fetch_nasa_weather
        from carbon.cef.curve import generate_dynamic_carbon_curve
        # ... (其余逻辑不变)
```

或者更彻底：将 `NASAKFactorSource` 标记为 deprecated，不再维护，只保留 re-export 适配器。

### 3.4 recsys/ 注入点设计（保持不动）

recsys/ 已经通过 `CIProvider Protocol` 实现了注入。唯一需要做的是确保 recsys/ 可以消费 carbon/ 的输出作为 CIProvider 的真实实现：

```python
# 在 api/composition.py 中装配
from recsys.ci_forecast import set_provider
from carbon.adapters import CarbonBasedCIProvider

# 将 carbon engine 的 CEF 预测接入 recsys 的 CIProvider
set_provider(CarbonBasedCIProvider(cef_engine=...))
```

这样 recsys/ 完全不需要修改，只需在组合根注入。

---

## 4. 目标依赖图

### 4.1 层次化依赖规则

```
Layer 0: config/          — 全局常量，零依赖
Layer 1: credit/          — 纯逻辑，仅依赖 Layer 0 + stdlib
         trust/           — 纯逻辑，仅依赖 Layer 0 + stdlib
Layer 2: carbon/physics/  — 纯物理模型，仅依赖 Layer 0 + numpy
         carbon/cef/      — CEF 生成，仅依赖 Layer 0 + numpy/scipy
         data_sources/    — 数据获取，仅依赖 Layer 0 + requests/pandas
Layer 3: carbon/pipeline/ — 核算编排，依赖 Layer 2 + Protocol(不直接 import Layer 1)
Layer 4: forecast/        — 预测模型，自包含
Layer 5: recsys/          — 产品层，依赖自己的内部模块 + Protocol 注入
Layer 6: api/             — 组合装配，依赖所有层（唯一允许"知道一切"的层）
```

### 4.2 允许的 import 方向

```
config/constants     ← 所有模块都可以 import

credit/protocols     ← carbon/pipeline, api/composition
credit/grading       ← credit/adapters, api/composition (仅)
credit/additionality ← credit/adapters, api/composition (仅)
credit/anti_double   ← credit/adapters, api/composition (仅)

trust/protocols      ← carbon/pipeline, api/composition
trust/manifest       ← trust/adapters, api/composition (仅)
trust/signed_assert  ← trust/adapters, api/composition (仅)
trust/hash_chain     ← trust/adapters, api/composition (仅)

carbon/physics       ← carbon/cef, carbon/pipeline, carbon/ml
carbon/cef           ← carbon/pipeline, api/composition
carbon/ml            ← scripts/, api/composition

carbon/pipeline      ← api/composition, scripts/ (仅)

data_sources/*       ← carbon/cef, carbon/pipeline, api/composition, scripts/
forecast/*           ← api/composition, recsys/ (通过 Protocol)

recsys/tariff        ← recsys/ 内部
recsys/station       ← recsys/ 内部
recsys/optimizer     ← recsys/ 内部
recsys/ci_forecast   ← recsys/ 内部 (Protocol 定义)
recsys/tools         ← recsys/ 内部
recsys/agents        ← recsys/ 内部
recsys/serving       ← recsys/ 内部
recsys/modal         ← recsys/ 内部
recsys/api           ← recsys/ 内部

api/composition      ← api/v4_compat, api/v5_core (组合根)
api/v4_compat        ← scripts/ (向后兼容)
api/v5_core          ← scripts/, tests/
```

### 4.3 禁止的 import 方向 (❌)

```
❌ carbon/physics → credit/*          (物理模型不需要知道碳信用)
❌ carbon/physics → trust/*           (物理模型不需要知道信任层)
❌ carbon/pipeline → credit/grading   (必须通过 Protocol)
❌ carbon/pipeline → trust/signed_*   (必须通过 Protocol)
❌ recsys/* → engine/*                (recsys 通过 CIProvider Protocol)
❌ recsys/* → credit/*                (recsys 不直接做碳信用)
❌ recsys/* → trust/*                 (recsys 不直接做信任签署)
❌ credit/* → carbon/*                (credit 不知道 carbon 的存在)
❌ trust/* → credit/*                 (trust 不知道 credit 的存在)
```

### 4.4 目标依赖图（可视化）

```
                         ┌──────────────────┐
                         │  config/constants │  Layer 0
                         └────────┬─────────┘
                                  │
              ┌───────────────────┼───────────────────┐
              │                   │                   │
    ┌─────────▼──────┐  ┌────────▼───────┐  ┌───────▼────────┐
    │  credit/*      │  │  trust/*       │  │ carbon/physics │  Layer 1-2
    │  (protocols.py)│  │  (protocols.py)│  │ carbon/cef     │
    │  (grading.py)  │  │  (manifest.py) │  │ data_sources/* │
    │  (addition...) │  │  (signed_*)    │  │                │
    └────────▲───────┘  └────────▲───────┘  └───────┬────────┘
             │                   │                   │
             │ Protocol          │ Protocol          │ import
             │ (not direct)      │ (not direct)      │
    ┌────────┴───────────────────┴──────┐            │
    │  carbon/pipeline/                 │◄───────────┘
    │  (batch.py, realtime.py)          │  Layer 3
    └───────────────────┬───────────────┘
                        │
    ┌───────────────────▼───────────────┐
    │  api/composition.py               │  Layer 6
    │  (依赖注入装配 — 唯一知道一切的层)  │
    └───┬───────────┬───────────────────┘
        │           │
   ┌────▼───┐  ┌───▼──────────┐
   │ recsys │  │ forecast     │  Layer 4-5
   │ (产品) │  │ (独立预测)   │
   └────────┘  └──────────────┘
```

---

## 5. 实施步骤

### 原则: 风险从低到高，每步可验证

```
Phase R1 (零风险)  → 添加新文件，不修改任何现有代码
Phase R2 (低风险)  → engine/ 重命名为 carbon/，添加 re-export shim
Phase R3 (中风险)  → 引入 Protocol + Adapter，解除 engine 对 credit/trust 的耦合
Phase R4 (中风险)  → 拆分 api/core.py，引入 composition root
Phase R5 (低风险)  → 修复 data_sources/grid_carbon.py
Phase R6 (零风险)  → 重构文档
```

### Phase R1: 添加 Protocol 层（零风险）

> 只添加新文件，不修改任何现有代码。全部是 additive change。

| Step | 操作 | 验证 |
|------|------|------|
| R1.1 | 创建 `credit/protocols.py` — 定义 CreditGrader, AdditionalityAssessor, CreditRegistry Protocol | `python -c "from credit.protocols import CreditGrader"` |
| R1.2 | 创建 `trust/protocols.py` — 定义 AssertionSigner, HashChainBuilder, ManifestTracker Protocol | `python -c "from trust.protocols import AssertionSigner"` |
| R1.3 | 创建 `credit/adapters.py` — 将现有 grading/additionality/anti_double_count 适配到 Protocol | 单元测试: 适配器行为与原函数一致 |
| R1.4 | 创建 `trust/adapters.py` — 将现有 signed_assertion/hash_chain/manifest 适配到 Protocol | 单元测试: 适配器行为与原函数一致 |
| R1.5 | 创建 `data_sources/protocols.py` — 定义 CarbonDataProvider Protocol | `python -c "from data_sources.protocols import CarbonDataProvider"` |

**退出标准**: 所有 Protocol 和 Adapter 可通过 import 测试，现有代码完全不受影响。

### Phase R2: engine/ → carbon/ 重命名（低风险）

> 通过 re-export shim 保持向后兼容。旧代码 `from engine.xxx import yyy` 仍然工作。

| Step | 操作 | 验证 |
|------|------|------|
| R2.1 | 创建 `carbon/` 目录结构: `physics/`, `cef/`, `ml/`, `pipeline/` | 目录存在 |
| R2.2 | 移动 `engine/physical_models.py` → `carbon/physics/models.py` | — |
| R2.3 | 移动 `engine/monte_carlo.py` → `carbon/physics/monte_carlo.py` | — |
| R2.4 | 移动 `engine/sensitivity.py` → `carbon/physics/sensitivity.py` | — |
| R2.5 | 移动 `engine/uk_physical_models.py` → `carbon/physics/uk_models.py` | — |
| R2.6 | 移动 `engine/cef_curve.py` → `carbon/cef/curve.py` | — |
| R2.7 | 移动 `engine/carbon_corrector.py` → `carbon/cef/corrector.py` | — |
| R2.8 | 移动 `engine/carbon_model.py` → `carbon/ml/carbon_model.py` | — |
| R2.9 | 移动 `engine/feature_builder.py` → `carbon/ml/feature_builder.py` | — |
| R2.10 | 移动 `engine/deep_forecast.py` → `carbon/ml/deep_forecast.py` | — |
| R2.11 | 移动 `engine/batch_engine.py` → `carbon/pipeline/batch.py`（暂不修改内容） | — |
| R2.12 | 移动 `engine/realtime_engine.py` → `carbon/pipeline/realtime.py`（暂不修改内容） | — |
| R2.13 | 将 `engine/` 变为 re-export shim: | — |

```python
# engine/__init__.py (R2.13 — re-export shim)
"""Backward compatibility shim. All modules moved to carbon/."""
import warnings
warnings.warn(
    "engine/ is deprecated. Use carbon/ instead.",
    DeprecationWarning, stacklevel=2
)

# Re-export everything from new locations
from carbon.physics.models import *
from carbon.physics.monte_carlo import *
from carbon.physics.sensitivity import *
from carbon.cef.curve import *
from carbon.pipeline.batch import *
from carbon.pipeline.realtime import *
```

```python
# engine/physical_models.py (R2.13 — per-module shim)
"""Backward compatibility shim → carbon.physics.models"""
from carbon.physics.models import *  # noqa: F401,F403
```

**退出标准**: 运行全量测试 `pytest tests/` 全部通过。所有 `from engine.xxx import yyy` 仍然工作（带 DeprecationWarning）。

### Phase R3: Protocol 注入解耦（中风险）

> 修改 carbon/pipeline/batch.py 和 carbon/pipeline/realtime.py，移除对 credit/trust 的直接 import。

| Step | 操作 | 验证 |
|------|------|------|
| R3.1 | 重构 `carbon/pipeline/batch.py`: 将 credit/trust import 改为 Protocol 参数 | 单元测试 batch pipeline |
| R3.2 | 重构 `carbon/pipeline/realtime.py`: 将 credit/trust import 改为构造器注入 | 单元测试 realtime pipeline |
| R3.3 | 创建 `api/composition.py`: 组合根，装配 Protocol 实现 | `python -c "from api.composition import create_lca_pipeline"` |
| R3.4 | 修改 `engine/__init__.py` shim: 通过 composition 提供默认实现 | re-export 仍然工作 |
| R3.5 | 修改 `scripts/lca_6.py`, `scripts/lca_12.py`: 使用 composition root | 脚本运行正常 |
| R3.6 | 更新所有测试中的 engine import → carbon import | `pytest tests/` 全部通过 |

**退出标准**: `carbon/pipeline/*.py` 中没有任何 `from credit.` 或 `from trust.` 的直接 import。所有 credit/trust 能力通过 Protocol 参数注入。

### Phase R4: API 层重构（中风险）

> 拆分 api/core.py 上帝入口。

| Step | 操作 | 验证 |
|------|------|------|
| R4.1 | 重命名 `api/core.py` → `api/v4_compat.py` | — |
| R4.2 | 重构 `api/v4_compat.py`: 使用 composition root 代替直接 import | `run_lca_accounting()` 正常工作 |
| R4.3 | 创建 `api/core.py` 作为 thin re-export: `from api.v4_compat import *` | 旧代码 `from api.core import ...` 仍工作 |
| R4.4 | 重构 `api/v5_core.py`: 同样使用 composition root | V5 API 正常工作 |
| R4.5 | 验证 recsys/ 的 CIProvider 可以通过 composition 注入 carbon 输出 | 集成测试 |

**退出标准**: `api/core.py` 和 `api/v5_core.py` 中没有 `from credit.` 或 `from trust.` 的直接 import（通过 composition root 间接使用）。

### Phase R5: 数据源清理（低风险）

| Step | 操作 | 验证 |
|------|------|------|
| R5.1 | 修复 `data_sources/grid_carbon.py`: `from lca import ...` → 正确模块路径 | import 不报错 |
| R5.2 | 将 `NASAKFactorSource` 标记为 deprecated, 添加 warning | 调用时有 deprecation warning |
| R5.3 | 更新 `engine/cef_curve.py` (现 `carbon/cef/curve.py`) 中对 grid_carbon 的引用 | CEF 生成正常 |
| R5.4 | 创建 `data_sources/__init__.py` 的 re-export, 明确标记 V4 deprecated 模块 | — |

**退出标准**: 没有任何断裂的 import，所有 deprecated 模块有明确标记。

### Phase R6: 文档重构（零风险）

> 见第 6 节详细方案。

| Step | 操作 | 验证 |
|------|------|------|
| R6.1 | 重写 README.md: 以 Phase 21 两层架构为组织原则 | — |
| R6.2 | 重写 CLAUDE.md: 按模块分层组织，标注 import 规则 | — |
| R6.3 | 更新 Plans.md: 添加重构 Phase 记录 | — |

**退出标准**: 新开发者阅读 README.md 后能在 5 分钟内理解项目架构。

---

## 6. 文档重构方案

### 6.1 README.md 新结构

```markdown
# AI4S VPP-EV 碳效优化与协同调度系统

> 建设任务三: 基于碳效可信计算的个性化充电策略推送与跨市场收益共享引擎

---

## 系统概览

[一段话描述: 这是什么系统，解决什么问题]

### 两层架构

| 层 | 职责 | 技术栈 | 场景覆盖 |
|----|------|--------|---------|
| **Layer 1** 确定性推荐引擎 | 充电站排名 + 碳核算 + 分级 | 纯 Python (recsys/) | 80% |
| **Layer 2** LLM 增值层 | 意图理解 + 叙事 + 主动洞察 | sglang + Qwen2.5 | 20% |

## 快速开始

### Layer 1: 推荐 API (无需 GPU)
[curl 示例]

### Layer 2: 对话 API (需要 sglang)
[curl 示例]

## 项目结构

### 🎯 产品层 (recsys/)
[描述 recsys 子模块]

### 🔧 基础设施层
[描述 carbon/, credit/, trust/, data_sources/, forecast/]

### 🚪 组合装配层 (api/)
[描述 composition root 和向后兼容]

## 模块依赖规则
[简洁的 import 规则表]

## 开发指南
[如何添加新的碳数据源, 如何添加新的推荐策略, 等]
```

### 6.2 CLAUDE.md 新结构

```markdown
# CLAUDE.md

## 项目概述
[一段话]

## 架构: 两层推荐引擎
[Layer 1 + Layer 2 简述]

## 模块边界与 Import 规则

### 严格禁止的 import 方向
[列出禁止项]

### Protocol 注入模式
[描述 CIProvider, CreditGrader, AssertionSigner 等]

## 关键文件速查
[列出每个模块的入口文件]

## 运行与测试
[pytest, uvicorn 命令]

## 开发约束
[LLM 不算数字, Protocol 优先, 等]
```

---

## 附录 A: Protocol 完整清单

| Protocol | 定义位置 | 实现位置 | 消费方 |
|----------|---------|---------|--------|
| `CIProvider` | recsys/ci_forecast.py | recsys/ci_forecast.py (默认), 可通过 carbon 适配 | recsys/ 全局 |
| `CreditGrader` | credit/protocols.py | credit/adapters.py → credit/grading.py | carbon/pipeline/ |
| `AdditionalityAssessor` | credit/protocols.py | credit/adapters.py → credit/additionality.py | carbon/pipeline/ |
| `CreditRegistry` | credit/protocols.py | credit/adapters.py → credit/anti_double_count.py | carbon/pipeline/ |
| `AssertionSigner` | trust/protocols.py | trust/adapters.py → trust/signed_assertion.py | carbon/pipeline/ |
| `HashChainBuilder` | trust/protocols.py | trust/adapters.py → trust/hash_chain.py | carbon/pipeline/ |
| `ManifestTracker` | trust/protocols.py | trust/adapters.py → trust/manifest.py | api/composition.py |
| `CarbonDataProvider` | data_sources/protocols.py | data_sources/realtime_source.py 等 | carbon/cef/ |

## 附录 B: 向后兼容策略

| 旧路径 | 新路径 | 兼容方式 |
|--------|--------|---------|
| `from engine.physical_models import ...` | `from carbon.physics.models import ...` | engine/ 下保留 re-export shim |
| `from engine.batch_engine import ...` | `from carbon.pipeline.batch import ...` | 同上 |
| `from engine.realtime_engine import ...` | `from carbon.pipeline.realtime import ...` | 同上 |
| `from engine.cef_curve import ...` | `from carbon.cef.curve import ...` | 同上 |
| `from api.core import run_lca_accounting` | `from api.v4_compat import run_lca_accounting` | api/core.py re-export |
| `from credit.grading import ...` | 不变 | credit/ 目录位置不变 |
| `from trust.signed_assertion import ...` | 不变 | trust/ 目录位置不变 |

## 附录 C: 迁移时间线估计

| Phase | 风险 | 预估工作量 | 测试要求 |
|-------|------|-----------|---------|
| R1 Protocol 层 | 零 | 2-3h | 单元测试 adapter |
| R2 重命名 | 低 | 3-4h | 全量 pytest |
| R3 Protocol 注入 | 中 | 4-6h | 全量 pytest + 集成测试 |
| R4 API 重构 | 中 | 2-3h | 全量 pytest + API 测试 |
| R5 数据源清理 | 低 | 1-2h | CEF 生成测试 |
| R6 文档 | 零 | 2-3h | 人工审阅 |
| **总计** | | **14-21h** | |

---

## 附录 D: 设计决策记录

### D1: 为什么不直接删除 engine/ 而是用 shim?

项目有多个 scripts/ 和 tests/ 引用 engine.*。立即删除会导致大面积修改。
Shim + DeprecationWarning 允许渐进迁移，新代码用 carbon/，旧代码自然衰减。

### D2: 为什么 Protocol 不放在单独的 contracts/ 包?

Protocol 的消费者和定义者应该尽可能近。CreditGrader Protocol 放在 credit/protocols.py
而不是 contracts/carbon.py，因为:
1. credit/ 是这些 Protocol 的"自然归属"
2. 减少需要新建的包数量
3. 与 recsys/ci_forecast.py 的 CIProvider 模式一致（Protocol 定义在使用方）

### D3: 为什么 api/composition.py 而不是用 DI 框架?

Python 生态中 DI 框架（如 dependency-injector）增加了学习成本和运行时开销。
Composition Root 模式（Mark Seemann）足够简单：一个函数，手动装配所有依赖。
对于本项目规模（~10 个 Protocol），手动装配完全足够。

### D4: recsys/ 为什么不动?

recsys/ 已经是 Phase 21 设计的良好实现:
- CIProvider Protocol 实现了依赖反转
- 内部层次清晰（数据→优化→工具→Agent→API）
- 不 import engine/credit/trust（完全自包含）
- 有完善的测试覆盖

动它的风险大于收益。唯一需要的是在 api/composition.py 中将 carbon 的输出通过
CIProvider 注入 recsys/，这是纯 additive change。
