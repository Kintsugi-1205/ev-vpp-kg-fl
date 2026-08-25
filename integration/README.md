# 两个系统的离线融合层

该目录在不修改 `vpp_kg` 和 AI4S 核心代码的前提下，完成可复现的离线科研融合：

```text
离线负荷预测场景
→ AI4S ChargingOptimizer 进行费用/碳效排序
→ vpp_kg ConstraintProjector 执行电网硬约束投影
→ AI4S 会话级 LCA 与积分换算
→ AI4S Merkle 块账本锚定融合过程
```

## 运行

在仓库根目录执行：

```powershell
python -m integration
```

严格调用原模块（任一模块失败即停止）：

```powershell
python -m integration --strict
```

批量运行全部示例场景并生成汇总实验结果：

```powershell
python -m integration `
  --scenario-dir integration/scenarios `
  --output artifacts/integration/batch
```

指定场景和输出目录：

```powershell
python -m integration `
  --scenario integration/scenarios/evening_peak.json `
  --output artifacts/integration/evening_peak
```

输出：

```text
artifacts/integration/evening_peak/
├── fusion_result.json
├── fusion_ledger.jsonl
├── comparison.csv
└── fusion_dashboard.html
```

批量模式额外生成 `batch_summary.json` 与 `batch_comparison.csv`，并为每个场景建立独立子目录。

`fusion_dashboard.html` 汇总以下内容，可直接用浏览器打开或打印为 PDF：

- 基线、仅 AI4S、仅 vpp_kg、融合四组对比；
- 本次融合候选方案、约束投影、费用、碳排、信用和积分；
- `vpp_kg` 原有 KG/联邦冻结历史基准；
- AI4S 原有 LCA、减排、RL 与平台验证结果；
- Merkle 账本校验和融合过程来源说明。

## 当前边界

- 当前仓库没有活动 KGv4 预测检查点，示例中的 `forecast_load_kw` 是明确标注的离线场景输入。
- 电网约束、推荐、LCA、积分和可信账本均直接调用两个原系统的现有实现。
- JSON 中记录统一单位、数据类型、模块文件指纹、实际后端及降级事件；默认允许带标签降级，`--strict` 可禁止降级。
- 后续只需把 `VppKgAdapter` 的场景预测输入替换为 KGv4 检查点预测，即可保持其余融合流程不变。
- 本代码是离线科研原型，不代表实时电网控制或生产 Fabric 网络。
