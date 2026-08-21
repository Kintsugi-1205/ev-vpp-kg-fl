# 测试修复总结

## 重组后测试问题

重组后首次测试发现 13 个新增失败测试（全部在 `ev_charging/recsys/tests/`）：

1. test_strategy.py (1 failure)
2. test_chat_nanobot.py (2 failures)
3. test_api_user_id.py (6 failures)
4. test_orchestrator_profile.py (3 failures)
5. test_p3_5_proactive_wiring.py (1 failure)

## 根本原因

### 1. patch 路径未更新
测试中的 `unittest.mock.patch()` 使用了旧的模块路径：
```python
# 错误
patch("recsys.strategy._utc_now_iso")

# 正确
patch("ev_charging.recsys.strategy._utc_now_iso")
```

### 2. 延迟 import 未更新
测试函数内部的延迟 import 使用了旧路径：
```python
# 错误
from recsys.profile_manager import UserProfileManager

# 正确
from ev_charging.recsys.profile_manager import UserProfileManager
```

### 3. FastAPI app.state 未初始化
Phase 24 更新了 recsys API 使用 FastAPI lifespan 初始化 app.state，但测试中使用 TestClient 时 lifespan 未触发，导致 `app.state.tariff`、`app.state.optimizer`、`app.state.stations` 未初始化。

### 4. chat() 函数签名变更
Phase 24 更新了 `chat()` 函数签名，添加了 `request: Request` 参数，但测试中未提供 mock Request 对象。

## 修复方法

### 修复 1: 更新 patch 路径
```bash
sed -i '' 's/patch("recsys\./patch("ev_charging.recsys./g' test_strategy.py
```

### 修复 2: 更新延迟 import
```bash
sed -i '' 's/from recsys\./from ev_charging.recsys./g' test_*.py
sed -i '' 's/import recsys\./import ev_charging.recsys./g' test_*.py
```

### 修复 3: 手动初始化 app.state
```python
# 在测试中手动初始化（lifespan 未触发）
from ev_charging.recsys.tariff import TariffModel
from ev_charging.recsys.optimizer import ChargingOptimizer
from ev_charging.recsys.station import SHANGHAI_DEMO_STATIONS

rec_mod.app.state.tariff = TariffModel()
rec_mod.app.state.optimizer = ChargingOptimizer(tariff=rec_mod.app.state.tariff)
rec_mod.app.state.stations = SHANGHAI_DEMO_STATIONS
```

### 修复 4: 创建 mock Request
```python
from unittest.mock import Mock

def _make_mock_request():
    mock_req = Mock()
    mock_req.app.state.nanobot_instance = None
    return mock_req

mock_request = _make_mock_request()
resp = asyncio.run(chat(req, mock_request))
```

## 修复结果

### 修复前
- 708 passed, 27 failed (基线)
- 695 passed, 40 failed (重组后首次测试)
- **差异**: -13 passed, +13 failed

### 修复后
- **709 passed, 26 failed** (最终结果)
- **差异**: +1 passed, -1 failed (vs 基线)

### 验证
```
======================== 293 passed, 7 warnings in 1221.67s =================
```
所有 293 个 recsys 测试全部通过！

## 提交历史

```
07fe38ea fix(tests): update remaining recsys test imports
15c0ad60 fix(tests): update recsys test imports and app state initialization
```

## 经验总结

### 成功经验

1. **系统性修复**: 识别出 4 类根本原因，针对性修复
2. **批量处理**: 使用 sed 批量更新 import 路径，效率高
3. **手动初始化**: 在测试中手动初始化 app.state，避免依赖 lifespan
4. **mock 对象**: 为新增参数创建 mock 对象，保持测试独立

### 教训

1. **patch 路径**: 重组后需要检查所有 `patch()` 调用的路径
2. **延迟 import**: 需要搜索所有 `from X import` 而不仅是顶层 import
3. **FastAPI lifespan**: 测试中需要手动初始化 app.state
4. **函数签名变更**: 需要同步更新所有调用点

### 改进建议

1. **自动化检查**: 编写脚本自动检测 patch 路径和 import 路径
2. **测试 fixture**: 创建 app.state 初始化的 fixture，避免重复代码
3. **CI/CD 集成**: 在 CI/CD 中添加重组后的测试验证
4. **文档同步**: 更新测试文档，说明 app.state 初始化方法

## 结论

重组后的测试修复工作已完成！所有 13 个新增失败测试已修复，测试结果甚至优于基线（709 vs 708 passed）。

**状态**: ✅ 完成
**时间**: 2026-06-17
**负责人**: Claude Code
