---
name: carbon-points
description: 碳积分系统——查余额、看兑换目录、兑换商品、查历史。用户问"我有多少碳积分"、"能兑换什么"、"兑换记录"时用。
---

# 碳积分查询与兑换

调用 `${AI4S_ROOT}/ev_charging/skills/nanobot_carbon_points.py`（用 `${AI4S_PYTHON}`）。

## When to use
- "我有多少碳积分" → balance
- "积分能换什么" → catalog
- "兑换 X" → redeem（带 --item）
- "兑换历史" → history

## Usage
```bash
${AI4S_PYTHON} ${AI4S_ROOT}/ev_charging/skills/nanobot_carbon_points.py --action balance --user <用户>
${AI4S_PYTHON} ${AI4S_ROOT}/ev_charging/skills/nanobot_carbon_points.py --action catalog
${AI4S_PYTHON} ${AI4S_ROOT}/ev_charging/skills/nanobot_carbon_points.py --action redeem --user <用户> --item <商品>
${AI4S_PYTHON} ${AI4S_ROOT}/ev_charging/skills/nanobot_carbon_points.py --action history --user <用户>
```
`--action` 必填（balance/catalog/redeem/history）。把 JSON 结果整理成中文。
