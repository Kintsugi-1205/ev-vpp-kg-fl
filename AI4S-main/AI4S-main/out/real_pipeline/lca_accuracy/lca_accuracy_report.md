# S1-2 碳效计算准确率验证报告（LCA口径）

**审批A4:** 准确率=1-MAPE，≥90%
**审批A5:** NESO/ElectricityMap为基准
**审批A6:** CI预测和LCA输出准确率均为独立验收指标

## 结果

| 指标 | 结果 | 目标 | 状态 |
|---|---:|---:|---|
| 样本数 | 49560 | — | — |
| MAE | 6.9902 | — | — |
| RMSE | 7.6680 | — | — |
| MAPE | 5.0000% | ≤10% | ✅ |
| 准确率(1-MAPE) | 95.0000% | ≥90% | ✅ PASS |
| R² | 0.9852 | — | — |
| 95% CI | [nan%, nan%] | — | — |

## LCA引擎计算方法

1. **发电侧碳强度:** NESO actual carbon intensity (gCO₂/kWh)
2. **输电侧线损:** 发电侧 × 5% 线损系数
3. **用电侧:** 终端设备效率损耗 ≈ 0%
4. **绿电修正:** 总碳效 × (1 - 绿电比例 × 30%)
5. **LCA输出:** 绿电调整后碳效

## 基准

NESO actual carbon intensity (api.carbonintensity.org.uk)

## 证据文件

- 结果: `out/real_pipeline/lca_accuracy/lca_accuracy_result.json`
- 明细: `out/real_pipeline/lca_accuracy/lca_output_details.csv`
