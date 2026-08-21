# 方案三：混合重组实施计划

> **目标**：按建设任务三的两个子任务重组代码，同时保持技术分层清晰
> **预计工期**：1-2 天（分 5 个阶段）
> **风险等级**：中等（需要全面测试）
> **回滚策略**：Git 分支隔离，每个阶段独立 commit

---

## 一、目标结构

```
AI4S/
├── carbon_trust/                   # 子任务一：碳效可信追溯（~45 文件）
│   ├── engine/                     # 碳核算引擎
│   │   ├── batch_engine.py         # 批处理引擎（已重构）
│   │   ├── realtime_engine.py      # 实时引擎
│   │   ├── cef_curve.py            # CEF 曲线生成
│   │   ├── monte_carlo.py          # Monte Carlo 模拟
│   │   ├── physical_models.py      # 物理模型
│   │   ├── contracts.py            # 数据契约（Phase 24 新增）
│   │   ├── report_io.py            # IO 分离（Phase 24 新增）
│   │   └── __init__.py
│   │
│   ├── credit/                     # 碳信用分级
│   │   ├── grading.py              # 信用分级
│   │   ├── additionality.py        # 额外性测试
│   │   ├── anti_double_count.py    # 防双重计数
│   │   ├── streaming_ranker.py     # 流式排名
│   │   ├── protocols.py            # Protocol 定义
│   │   ├── contract/               # 碳积分合约
│   │   │   ├── credit_contract.py
│   │   │   └── __init__.py
│   │   ├── points/                 # 积分系统
│   │   │   ├── points_ledger.py
│   │   │   ├── points_service.py
│   │   │   └── __init__.py
│   │   └── __init__.py
│   │
│   ├── trust/                      # 可信存证
│   │   ├── manifest.py             # 数据溯源
│   │   ├── receipt.py              # 计算收据
│   │   ├── signed_assertion.py     # HMAC 签名
│   │   ├── verify.py               # 独立验证
│   │   ├── hash_chain.py           # 哈希链
│   │   ├── merkle.py               # Merkle 树（Phase 23）
│   │   ├── protocols.py            # Protocol 定义
│   │   ├── ledger/                 # 区块链存证（Phase 23）
│   │   │   ├── block_ledger.py
│   │   │   ├── anchor.py
│   │   │   └── __init__.py
│   │   ├── zkp/                    # 零知识证明（Phase 23）
│   │   │   ├── pedersen.py
│   │   │   ├── range_proof.py
│   │   │   ├── zk_assertion.py
│   │   │   └── __init__.py
│   │   ├── credit_registry/        # 信用注册表
│   │   │   └── credits.jsonl
│   │   └── __init__.py
│   │
│   ├── forecast/                   # 碳强度预测
│   │   ├── forecaster.py           # 预测器接口
│   │   ├── v23/                    # v23 预测模型
│   │   │   ├── __init__.py         # ShortTermCIForecaster
│   │   │   ├── forecast_7day_v3.py
│   │   │   ├── clean_forecast_st.py
│   │   │   └── ...
│   │   └── __init__.py
│   │
│   └── __init__.py                 # carbon_trust 包初始化
│
├── ev_charging/                    # 子任务二：个性化充电（~35 文件）
│   ├── recsys/                     # 推荐系统主体
│   │   ├── api/                    # API 层
│   │   │   ├── recommend.py        # 推荐 API（Phase 24 重构）
│   │   │   ├── chat.py             # 聊天 API（Phase 24 重构）
│   │   │   ├── voice.py            # 语音 API
│   │   │   ├── envelope.py         # → 移至 infrastructure/core
│   │   │   └── __init__.py
│   │   ├── agents/                 # nanobot agents
│   │   │   ├── orchestrator.py     # 编排器（Phase 24 更新）
│   │   │   ├── intent_parser.py
│   │   │   ├── narrator.py
│   │   │   ├── proactive.py
│   │   │   └── __init__.py
│   │   ├── tariff.py               # 分时电价
│   │   ├── optimizer.py            # 多目标优化
│   │   ├── ci_forecast.py          # CI 预测接口
│   │   ├── profile.py              # 用户画像
│   │   ├── profile_manager.py      # 画像管理
│   │   ├── feature_extractor.py    # 特征提取
│   │   ├── segmenter.py            # 用户分群
│   │   ├── cold_start.py           # 冷启动
│   │   ├── strategy_adjuster.py    # 策略调整
│   │   ├── feedback*.py            # 反馈系统
│   │   ├── storage/                # 存储层
│   │   │   ├── ids.py
│   │   │   ├── profile_store.py
│   │   │   └── __init__.py
│   │   ├── serving/                # LLM 服务
│   │   │   ├── llm_client.py
│   │   │   └── __init__.py
│   │   ├── rl/                     # 强化学习
│   │   │   ├── charging_env.py
│   │   │   ├── rl_strategy.py
│   │   │   ├── train_policy.py
│   │   │   └── __init__.py
│   │   ├── modal/                  # 多模态
│   │   │   ├── asr.py
│   │   │   ├── tts.py
│   │   │   └── __init__.py
│   │   ├── tools/                  # nanobot 工具
│   │   │   ├── registry.py
│   │   │   └── __init__.py
│   │   ├── protocols.py            # Protocol 定义
│   │   └── __init__.py
│   │
│   ├── stations/                   # 充电站数据（从 data_sources 提取）
│   │   ├── charging_stations.py    # OCM API + seed 数据
│   │   ├── station_routing.py      # 高德路线 + haversine
│   │   ├── station.py              # 充电站属性（从 recsys 移入）
│   │   └── __init__.py
│   │
│   ├── skills/                     # nanobot 技能脚本
│   │   ├── nanobot_ev_recommend.py # EV 推荐技能
│   │   └── __init__.py
│   │
│   └── __init__.py                 # ev_charging 包初始化
│
├── infrastructure/                 # 共享基础设施（~20 文件）
│   ├── api/                        # API 组合根
│   │   ├── composition.py          # 组合根（Phase 24 重构）
│   │   ├── core.py                 # V4 API
│   │   ├── v5_core.py              # V5 API
│   │   └── __init__.py
│   │
│   ├── config/                     # 配置
│   │   ├── constants.py            # 物理常量（Phase 24 更新）
│   │   ├── params.yaml             # 参数配置
│   │   └── __init__.py
│   │
│   ├── core/                       # 核心共享（Phase 24 新增）
│   │   ├── envelope.py             # API 信封（从 recsys 移入）
│   │   └── __init__.py
│   │
│   ├── data_sources/               # 碳数据源（保留 EM/NASA/MEE）
│   │   ├── grid_carbon.py          # 多源 CEF（Phase 24 修复）
│   │   ├── realtime_source/        # 实时碳强度（Phase 24 重构）
│   │   │   ├── __init__.py
│   │   │   ├── em_source.py
│   │   │   ├── cache.py
│   │   │   └── ...
│   │   ├── degradation_chain.py    # 数据降级链
│   │   ├── sustaingym_load.py      # SustainGym 数据
│   │   ├── load_profiles.py        # 负荷曲线（Phase 24 提取）
│   │   └── __init__.py
│   │
│   └── __init__.py                 # infrastructure 包初始化
│
├── tests/                          # 统一测试（~150 文件）
│   ├── carbon_trust/               # 子任务一测试
│   │   ├── test_engine.py
│   │   ├── test_credit.py
│   │   ├── test_trust.py
│   │   └── test_forecast.py
│   ├── ev_charging/                # 子任务二测试
│   │   ├── test_recsys.py
│   │   ├── test_optimizer.py
│   │   ├── test_profile.py
│   │   └── ...
│   ├── infrastructure/             # 基础设施测试
│   │   ├── test_composition.py
│   │   ├── test_constants.py
│   │   └── ...
│   ├── integration/                # 集成测试
│   │   ├── test_task3_e2e.py
│   │   └── ...
│   ├── conftest.py                 # pytest fixtures（Phase 24 更新）
│   └── ...
│
├── docs/                           # 文档
│   ├── task3-architecture.md       # 建设任务三架构图
│   ├── subtask3-build-approach.md
│   ├── task3-implementation-guide.md
│   └── ...
│
├── scripts/                        # 入口脚本
│   ├── lca_6.py                    # V4 入口（6月）
│   ├── lca_12.py                   # V4 入口（12月）
│   ├── lca_validate.py             # 验证脚本
│   └── demo_personalization.py     # 个性化演示
│
├── data/                           # 数据文件
│   ├── sustaingym/
│   ├── gridcharge/
│   └── ...
│
├── pyproject.toml                  # 项目配置（Phase 24 新增）
├── CLAUDE.md                       # Claude 指导文档
└── README.md                       # 项目说明
```

---

## 二、迁移清单

### 阶段 1：创建目录结构（无文件移动）

| 操作 | 路径 | 说明 |
|------|------|------|
| 创建 | `carbon_trust/__init__.py` | 子任务一包 |
| 创建 | `ev_charging/__init__.py` | 子任务二包 |
| 创建 | `infrastructure/__init__.py` | 基础设施包 |
| 创建 | `ev_charging/stations/__init__.py` | 充电站子包 |
| 创建 | `ev_charging/skills/__init__.py` | 技能子包 |
| 更新 | `tests/` 子目录 | 按子任务分组 |

### 阶段 2：移动 carbon_trust 模块（~45 文件）

| 源路径 | 目标路径 | 文件数 |
|--------|----------|--------|
| `engine/` | `carbon_trust/engine/` | 8 |
| `credit/` | `carbon_trust/credit/` | 12 |
| `trust/` | `carbon_trust/trust/` | 18 |
| `forecast/` | `carbon_trust/forecast/` | 7 |

**关键文件**：
- `engine/batch_engine.py` - Phase 24 刚重构，import 已清理
- `engine/cef_curve.py` - Phase 24 移除了延迟 import
- `credit/protocols.py` - Protocol 定义，被 recsys 引用
- `trust/protocols.py` - Protocol 定义，被 api/composition 引用

### 阶段 3：移动 ev_charging 模块（~35 文件）

| 源路径 | 目标路径 | 文件数 |
|--------|----------|--------|
| `recsys/` | `ev_charging/recsys/` | 28 |
| `data_sources/charging_stations.py` | `ev_charging/stations/charging_stations.py` | 1 |
| `data_sources/station_routing.py` | `ev_charging/stations/station_routing.py` | 1 |
| `scripts/nanobot_ev_recommend.py` | `ev_charging/skills/nanobot_ev_recommend.py` | 1 |

**关键文件**：
- `recsys/api/recommend.py` - Phase 24 重构，使用 FastAPI lifespan
- `recsys/api/chat.py` - Phase 24 重构，使用 FastAPI lifespan
- `recsys/agents/orchestrator.py` - Phase 24 更新，引用 ShortTermCIForecaster

### 阶段 4：移动 infrastructure 模块（~20 文件）

| 源路径 | 目标路径 | 文件数 |
|--------|----------|--------|
| `api/` | `infrastructure/api/` | 4 |
| `config/` | `infrastructure/config/` | 3 |
| `core/` | `infrastructure/core/` | 2 |
| `data_sources/grid_carbon.py` | `infrastructure/data_sources/grid_carbon.py` | 1 |
| `data_sources/realtime_source/` | `infrastructure/data_sources/realtime_source/` | 8 |
| `data_sources/degradation_chain.py` | `infrastructure/data_sources/degradation_chain.py` | 1 |
| `data_sources/sustaingym_load.py` | `infrastructure/data_sources/sustaingym_load.py` | 1 |
| `data_sources/load_profiles.py` | `infrastructure/data_sources/load_profiles.py` | 1 |

**关键文件**：
- `api/composition.py` - 组合根，引用所有 Protocol
- `config/constants.py` - 物理常量，被所有模块引用

### 阶段 5：更新 import 路径（~150 文件）

**影响范围**：
- 所有 `.py` 文件的 `from engine import ...` → `from carbon_trust.engine import ...`
- 所有 `.py` 文件的 `from credit import ...` → `from carbon_trust.credit import ...`
- 所有 `.py` 文件的 `from trust import ...` → `from carbon_trust.trust import ...`
- 所有 `.py` 文件的 `from forecast import ...` → `from carbon_trust.forecast import ...`
- 所有 `.py` 文件的 `from recsys import ...` → `from ev_charging.recsys import ...`
- 所有 `.py` 文件的 `from api import ...` → `from infrastructure.api import ...`
- 所有 `.py` 文件的 `from config import ...` → `from infrastructure.config import ...`
- 所有 `.py` 文件的 `from core import ...` → `from infrastructure.core import ...`
- 所有 `.py` 文件的 `from data_sources import ...` → `from infrastructure.data_sources import ...`

**估计工作量**：
- 使用 `sed` 批量替换：~200 处 import
- 手动修复特殊 case：~10 处
- 测试验证：~50 个测试文件

---

## 三、依赖关系分析

### 关键依赖链（迁移顺序）

```
infrastructure/config/constants.py
    ↓ 被所有模块引用
infrastructure/core/envelope.py
    ↓ 被 api + recsys 引用
infrastructure/data_sources/
    ↓ 被 engine + recsys 引用
carbon_trust/engine/
    ↓ 被 api + recsys 引用
carbon_trust/credit/
    ↓ 被 api 引用
carbon_trust/trust/
    ↓ 被 api 引用
carbon_trust/forecast/
    ↓ 被 recsys 引用
infrastructure/api/composition.py
    ↓ 组合根，引用所有 Protocol
ev_charging/recsys/
    ↓ 引用 infrastructure + carbon_trust
```

### 迁移顺序（按依赖倒序）

1. **infrastructure/**（最底层，无依赖）
2. **carbon_trust/**（依赖 infrastructure）
3. **ev_charging/**（依赖 infrastructure + carbon_trust）

---

## 四、风险与缓解

### 风险 1：Import 路径错误（高概率）

**缓解措施**：
- 使用 `pylint --disable=all --enable=E0401` 检查所有 import
- 使用 `mypy` 类型检查
- 每个阶段后运行完整测试套件

### 风险 2：循环依赖（中概率）

**缓解措施**：
- 迁移前用 `pydeps` 生成依赖图
- 迁移后对比依赖图，确保无新增循环
- 重点关注 `carbon_trust` ↔ `ev_charging` 边界

### 风险 3：测试失败（高概率）

**缓解措施**：
- 每个阶段后运行 `pytest`，失败立即回滚
- 优先迁移有完整测试覆盖的模块
- 保留旧 import 路径的兼容层（临时）

### 风险 4：Git 历史丢失（低概率）

**缓解措施**：
- 使用 `git mv` 而非 `mv` + `git add`
- 每个阶段独立 commit，便于 bisect
- 创建 `backup/pre-reorg` 分支

---

## 五、实施步骤

### Phase 1：准备工作（2 小时）

```bash
# 1. 创建备份分支
git checkout -b backup/pre-reorg
git checkout -b feature/reorg-task3

# 2. 生成当前依赖图
pydeps engine credit trust forecast recsys api config core data_sources \
  --max-bacon=2 --cluster -o docs/dependencies-before.png

# 3. 运行完整测试，记录基线
pytest --tb=short > docs/test-baseline-before.txt

# 4. 统计 import 数量
grep -r "^from \|^import " --include="*.py" | wc -l
```

### Phase 2：创建目录结构（30 分钟）

```bash
# 创建顶层包
mkdir -p carbon_trust ev_charging infrastructure
touch carbon_trust/__init__.py ev_charging/__init__.py infrastructure/__init__.py

# 创建子包
mkdir -p ev_charging/stations ev_charging/skills
touch ev_charging/stations/__init__.py ev_charging/skills/__init__.py

# 更新测试目录
mkdir -p tests/carbon_trust tests/ev_charging tests/infrastructure tests/integration
```

### Phase 3：移动 infrastructure（1 小时）

```bash
# 移动 config（最底层）
git mv config infrastructure/

# 移动 core
git mv core infrastructure/

# 移动 api
git mv api infrastructure/

# 移动 data_sources（保留充电站相关的）
git mv data_sources/grid_carbon.py infrastructure/data_sources/
git mv data_sources/realtime_source infrastructure/data_sources/
git mv data_sources/degradation_chain.py infrastructure/data_sources/
git mv data_sources/sustaingym_load.py infrastructure/data_sources/
git mv data_sources/load_profiles.py infrastructure/data_sources/

# 提交
git commit -m "refactor: move infrastructure modules to infrastructure/"
```

### Phase 4：移动 carbon_trust（2 小时）

```bash
# 移动 engine
git mv engine carbon_trust/

# 移动 credit
git mv credit carbon_trust/

# 移动 trust
git mv trust carbon_trust/

# 移动 forecast
git mv forecast carbon_trust/

# 提交
git commit -m "refactor: move carbon_trust modules to carbon_trust/"
```

### Phase 5：移动 ev_charging（2 小时）

```bash
# 移动 recsys
git mv recsys ev_charging/

# 移动充电站相关
git mv data_sources/charging_stations.py ev_charging/stations/
git mv data_sources/station_routing.py ev_charging/stations/
git mv scripts/nanobot_ev_recommend.py ev_charging/skills/

# 提交
git commit -m "refactor: move ev_charging modules to ev_charging/"
```

### Phase 6：更新 import 路径（3-4 小时）

```bash
# 批量替换 infrastructure
find . -name "*.py" -type f -exec sed -i '' \
  -e 's/^from config /from infrastructure.config /g' \
  -e 's/^from core /from infrastructure.core /g' \
  -e 's/^from api /from infrastructure.api /g' \
  -e 's/^from data_sources /from infrastructure.data_sources /g' \
  {} +

# 批量替换 carbon_trust
find . -name "*.py" -type f -exec sed -i '' \
  -e 's/^from engine /from carbon_trust.engine /g' \
  -e 's/^from credit /from carbon_trust.credit /g' \
  -e 's/^from trust /from carbon_trust.trust /g' \
  -e 's/^from forecast /from carbon_trust.forecast /g' \
  {} +

# 批量替换 ev_charging
find . -name "*.py" -type f -exec sed -i '' \
  -e 's/^from recsys /from ev_charging.recsys /g' \
  {} +

# 提交
git commit -m "refactor: update all import paths for reorganization"
```

### Phase 7：修复特殊 case（1-2 小时）

```bash
# 检查 import 错误
pylint --disable=all --enable=E0401 carbon_trust ev_charging infrastructure

# 手动修复
# - 相对 import（from .module import ...）
# - 动态 import（importlib.import_module）
# - 字符串中的模块名（如 logging 配置）
```

### Phase 8：验证（2 小时）

```bash
# 运行完整测试
pytest --tb=short > docs/test-baseline-after.txt

# 对比测试结果
diff docs/test-baseline-before.txt docs/test-baseline-after.txt

# 生成新依赖图
pydeps carbon_trust ev_charging infrastructure \
  --max-bacon=2 --cluster -o docs/dependencies-after.png

# 检查循环依赖
pycycle --here

# 提交
git commit -m "refactor: verify reorganization, fix remaining issues"
```

---

## 六、验证清单

- [ ] 所有测试通过（pytest）
- [ ] 无 import 错误（pylint E0401）
- [ ] 无循环依赖（pycycle）
- [ ] 依赖图清晰（pydeps）
- [ ] 文档更新（CLAUDE.md, README.md）
- [ ] 入口脚本正常工作（lca_6.py, lca_12.py）
- [ ] API 正常工作（composition.py）
- [ ] recsys 正常工作（recommend.py, chat.py）

---

## 七、回滚计划

如果某个阶段失败：

```bash
# 回滚到上一个 commit
git reset --hard HEAD~1

# 或者回滚到备份分支
git checkout backup/pre-reorg
```

---

## 八、后续工作

1. **更新文档**（1 小时）
   - 更新 CLAUDE.md 的目录结构
   - 更新 README.md 的模块说明
   - 添加 `docs/reorganization-guide.md`

2. **添加架构守护**（30 分钟）
   - 添加 `tests/architecture/test_dependencies.py`
   - 确保 `ev_charging` 不直接 import `carbon_trust` 内部
   - 确保所有跨子任务调用经过 `infrastructure/api/composition.py`

3. **优化 import 性能**（可选）
   - 使用 `__all__` 限制导出
   - 添加延迟 import 到非关键路径

---

## 九、成本估算

| 阶段 | 时间 | 风险 |
|------|------|------|
| 准备工作 | 2h | 低 |
| 创建目录 | 0.5h | 低 |
| 移动 infrastructure | 1h | 中 |
| 移动 carbon_trust | 2h | 中 |
| 移动 ev_charging | 2h | 中 |
| 更新 import | 3-4h | 高 |
| 修复特殊 case | 1-2h | 高 |
| 验证 | 2h | 低 |
| **总计** | **14-16h** | **中等** |

---

## 十、决策点

在开始前需要确认：

1. **是否保留旧的 import 路径作为兼容层？**
   - 推荐：不保留（一次性切换，避免维护两套路径）
   - 备选：保留 1 个版本周期（添加 deprecation warning）

2. **测试目录是否也重组？**
   - 推荐：是（按子任务分组，与代码结构一致）
   - 备选：否（保持扁平，减少改动）

3. **是否同时更新文档？**
   - 推荐：是（一次性完成，避免文档-代码漂移）
   - 备选：否（后续单独更新）

---

准备好了就告诉我，我们可以开始实施！
