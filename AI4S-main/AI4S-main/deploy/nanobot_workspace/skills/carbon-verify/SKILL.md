---
name: carbon-verify
description: 碳效可信验证与 LCA 全链路碳核算——某次充电的碳排核算、链上溯源/ZKP 验证、仪表盘。用户问"这次充电排了多少碳/怎么算的"、"验证碳数据真不真"、"给我看碳仪表盘"时用。
---

# 碳效验证 + LCA + 仪表盘

调用 `${AI4S_ROOT}/ev_charging/skills/nanobot_carbon_verify.py`（用 `${AI4S_PYTHON}`）。

## When to use
- "这次充电排放多少 / LCA 怎么算" → lca（带 --episode）
- "碳数据上链了吗 / 怎么验证" → chain 或 zkp
- "给我碳仪表盘" → dashboard

## Usage
```bash
${AI4S_PYTHON} ${AI4S_ROOT}/ev_charging/skills/nanobot_carbon_verify.py --action lca --episode <会话id> --date 2025-06-15
${AI4S_PYTHON} ${AI4S_ROOT}/ev_charging/skills/nanobot_carbon_verify.py --action chain --episode <会话id>
${AI4S_PYTHON} ${AI4S_ROOT}/ev_charging/skills/nanobot_carbon_verify.py --action dashboard --out /tmp/dashboard.json
```
`--action` 必填（chain/zkp/dashboard/lca）。整理 JSON 输出给用户。
