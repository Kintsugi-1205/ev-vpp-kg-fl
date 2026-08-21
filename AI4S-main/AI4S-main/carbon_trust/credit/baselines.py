"""碳核算基线单一真实源（额外性 / 评级 / 积分共用）。

历史问题：``additionality.py`` 默认 ``baseline_intensity=793.4``（MEE 上海电网均值），
而积分/评级口径重构后改用场景均值 570.0；两套基线并存导致跨模块口径漂移。
本模块集中两个语义不同的常量，禁止业务代码再硬编码 793.4 / 570.0。

- ``SCENARIO_BASELINE_G_PER_KWH``：额外性 / 评级 / 积分核算基线（反事实=场景均值）。
- ``COAL_BASELINE_G_PER_KWH``：仅用于「相当于替代煤电减排 XX kg」文案展示，
  不参与积分/评级折算（避免额外性折减二次膨胀）。
- ``GREEN_RATIO_THRESHOLD``：绿色充电最低绿电占比门槛（额外性 barrier test 触发线）。
"""
from __future__ import annotations

SCENARIO_BASELINE_G_PER_KWH: float = 570.0
COAL_BASELINE_G_PER_KWH: float = 793.4
GREEN_RATIO_THRESHOLD: float = 0.05

__all__ = [
    "SCENARIO_BASELINE_G_PER_KWH",
    "COAL_BASELINE_G_PER_KWH",
    "GREEN_RATIO_THRESHOLD",
]
