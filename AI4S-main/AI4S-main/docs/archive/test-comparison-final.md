# 测试对比最终报告

## 基线（重组前）
- ✅ 708 passed
- ❌ 27 failed
- ⚠️ 9 errors
- ⏸️ 3 skipped
- **总计**: 747 tests

## 重组后
- ✅ 695 passed
- ❌ 40 failed
- ⚠️ 9 errors
- ⏸️ 3 skipped
- **总计**: 747 tests

## 差异分析
- **测试收集**: 747/747 (100%) ✅
- **通过减少**: 13 tests (708 → 695)
- **失败增加**: 13 tests (27 → 40)
- **Errors**: 无变化 (9)
- **Skipped**: 无变化 (3)

## 新增失败测试（13 个）

### ev_charging/recsys/tests/ (13 failures)
1. test_api_user_id.py (6 failures)
   - test_carbon_heavy_profile_raises_carbon_weight
   - test_cost_heavy_profile_raises_cost_weight
   - test_cross_request_hits_same_profile
   - test_no_user_id_uses_request_weights
   - test_no_user_id_no_crash
   - test_user_hash_in_response_not_plaintext

2. test_orchestrator_profile.py (3 failures)
   - test_loads_profile_when_user_and_store
   - test_user_id_in_profile_load
   - test_profile_weights_injected

3. test_chat_nanobot.py (2 failures)
   - test_nanobot_branch_carries_tools_used
   - test_nanobot_missing_tools_used_does_not_fall_back

4. test_p3_5_proactive_wiring.py (1 failure)
   - test_chat_proactive_empty_when_ci_provider_fails

5. test_strategy.py (1 failure)
   - test_strategy_id_deterministic

## 可能原因
这些失败很可能是由于 recsys 模块内部的 import 路径未完全更新，或者某些测试依赖于旧的模块结构。

## 下一步
1. 检查 ev_charging/recsys/ 内部的 import 路径
2. 修复 13 个新增失败测试
3. 确保测试结果与基线一致
