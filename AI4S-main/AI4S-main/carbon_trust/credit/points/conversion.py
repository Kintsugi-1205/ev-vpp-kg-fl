"""减排 → 碳积分转换规则（Phase 23C, T3-3；碳普惠口径修订）。

把核销的减排量（credited_kg，来自 credit/grading 结果）换成积分。

修订要点（对齐国内碳普惠体系记账口径）：
- 等级折减只发生一次：grading 已按信用因子（A=1.0/B=0.7/C=0.3）折算出
  credited_kg，这里不再乘等级倍率二次折减（旧版 C 级实得仅 9%）；
- 单笔软饱和封顶：低于知点（cap×SOFT_KNEE_RATIO）保持线性，不改动常规
  充电的既有口径；高于知点后按指数曲线平滑逼近 MAX_POINTS_PER_SESSION，
  既保留站间/电量差异（不再一刀切 100），又防止大电量单笔刷分。相比旧版
  硬封顶 min(cap, ...)——大电量绿电充电会集体触顶、失去区分度——软饱和
  让「充满一大笔」的高分区仍单调可比，同时永远 < cap。

费率与封顶为模块常量，标注可迁移至 config/recsys.yaml（决策：academic 零运维，暂内联）。
"""
from __future__ import annotations

import math

# 每 kg CO2 减排的基础积分
RATE_PER_KG = 10.0

# 单笔充电积分封顶（蚂蚁森林公共充电每笔封顶 960g 绿色能量的同款思想）
MAX_POINTS_PER_SESSION = 100

# 软饱和知点比例：raw 积分低于 cap×SOFT_KNEE_RATIO 时保持线性（常规充电口径不变），
# 高于知点则进入平滑压缩区，逼近 cap 但不触及。
SOFT_KNEE_RATIO = 0.9

# 软饱和曲率尺度（相对 cap）：越大过渡越平缓、知点上方的差异保留越明显。
SOFT_SCALE_RATIO = 0.6


def carbon_to_points(
    credited_kg: float,
    grade: str,
    rate_per_kg: float = RATE_PER_KG,
    max_points: int = MAX_POINTS_PER_SESSION,
) -> int:
    """把核销减排量换算成碳积分（向下取整、单笔软饱和封顶的非负整数）。

    credited_kg <= 0 → 0。grade 仅作记账标注保留在签名中：等级差异
    已体现在 grading 折算后的 credited_kg 里，此处不再按等级二次折减。

    积分口径：raw = credited_kg × rate_per_kg。
    - raw ≤ 知点（max_points × SOFT_KNEE_RATIO）→ 线性取整（口径与旧版一致）；
    - raw > 知点 → 知点 + 剩余额度 ×(1 - e^(-(raw-知点)/scale))，单调递增、
      渐近 max_points 但恒 < max_points（大额单笔无法刷满、仍保留差异）。
    """
    if credited_kg <= 0:
        return 0
    raw = credited_kg * rate_per_kg
    knee = max_points * SOFT_KNEE_RATIO
    if raw <= knee:
        return int(raw)
    scale = max_points * SOFT_SCALE_RATIO
    softened = knee + (max_points - knee) * (1.0 - math.exp(-(raw - knee) / scale))
    return int(softened)
