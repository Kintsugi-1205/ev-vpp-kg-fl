# 测试对比报告

## 基线（重组前）
- ✅ 708 passed
- ❌ 27 failed
- ⚠️ 9 errors
- ⏸️ 3 skipped
- **总计**: 747 tests collected

## 重组后
- ✅ 416 passed
- ❌ 26 failed
- ⚠️ 9 errors
- ⏸️ 3 skipped
- **总计**: 454 tests collected

## 差异分析
- **丢失测试**: 747 - 454 = 293 tests
- **原因**: 某些测试文件有 import 错误，未被收集

## 需要修复的测试文件

### ERROR 状态（未收集）
1. tests/test_integration.py (9 errors)
   - TestOutputColumns::test_all_required_columns_present
   - TestIntensityRanges (3 tests)
   - TestSavedCarbonPositive (2 tests)
   - TestCreditGradeDiversity (3 tests)

### FAILED 状态（已收集但失败）
1. tests/test_numerical_benchmarks.py (4 failures)
2. tests/test_points_service.py (4 failures)
3. tests/test_recsys_full.py (1 failure)
4. tests/test_recsys_integration.py (5 failures)
5. tests/test_v4_trust_credit.py (2 failures)
6. tests/test_v5_modules.py (6 failures)

## 下一步
1. 修复 test_integration.py 的 import 错误
2. 检查其他测试文件是否有 import 问题
3. 确保所有 747 个测试都被收集
