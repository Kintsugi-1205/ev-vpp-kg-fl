---
name: ev-charging-recommend
description: EV 充电策略推荐——路线续航能否到达、目的地充电站推荐、停留期间碳强度。用户问"能不能开到X"、"哪里充电"、"这趟充电多少碳"时用。
---

# EV 充电站与续航推荐

调用 `${AI4S_ROOT}/ev_charging/skills/nanobot_ev_recommend.py`（用 `${AI4S_PYTHON}`）。

## When to use
- "我从 A 到 B，电量够吗 / 中途要充电吗" → 路线续航分析
- "在 X 附近推荐充电站" → 目的地充电推荐
- "这趟充电的碳强度多少" → 碳强度查询

## Usage
```bash
# 目的地充电推荐（默认上海，可加 --region）
${AI4S_PYTHON} ${AI4S_ROOT}/ev_charging/skills/nanobot_ev_recommend.py \
  --mode recommend --dest "静安寺" --soc 40 --target-soc 90 --hours 2

# 路线续航 + 沿途充电（带出发地）
${AI4S_PYTHON} ${AI4S_ROOT}/ev_charging/skills/nanobot_ev_recommend.py \
  --mode recommend --from-loc "浦东机场" --dest "虹桥机场" --soc 50 --hours 3

# 仅查碳强度
${AI4S_PYTHON} ${AI4S_ROOT}/ev_charging/skills/nanobot_ev_recommend.py --mode carbon_only
```
参数：`--soc`(当前电量%)、`--target-soc`(目标充到%)、`--hours`(停留小时)、`--from-loc`/`--dest`(地名自动转坐标)。把脚本 JSON 输出整理成中文给用户。

## Output format（必须遵守）

推荐充电站时，除中文说明外**必须**追加一个 `ev-stations` fenced 代码块，内容为 3-5 个站点的 JSON 数组（WebUI 会渲染成可点击的选项卡片）：

````markdown
```ev-stations
[
  {"name": "国网虹桥枢纽充电站", "distance_km": 1.2, "carbon_points": 58, "price": "1.2元/kWh", "tags": ["快充", "低碳时段"]},
  {"name": "特来电延安西路站", "distance_km": 2.5, "carbon_points": 45, "price": "1.0元/kWh", "tags": ["慢充", "便宜"]},
  {"name": "星星充电古北路站", "distance_km": 3.1, "carbon_points": 52, "price": "1.4元/kWh", "tags": ["快充"]}
]
```
````

字段：`name`(站名，取自脚本输出)、`distance_km`(距离)、`carbon_points`(预估碳积分奖励，可按 `预估充电量kWh × 碳强度折扣` 估算或直接用脚本给出的值)、`price`(电价)、`tags`(特征标签)。

用户点击卡片后会发来「我选择：<站名>」——收到后视为用户确认该站，继续为其办理：给出导航要点、预计充电时长/费用与本次可获碳积分，不要再重复输出 ev-stations 代码块。

