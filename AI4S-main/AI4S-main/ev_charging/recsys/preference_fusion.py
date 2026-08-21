"""画像权重 vs 单轮显式偏好融合（P3-3）。

融合规则（决策 D2）：
- 本轮显式 > 画像默认
- 画像补全未表达维度（explicit 中 None 或缺失的维度保留 profile 值）
- 返回值归一化为和=1
- 纯函数、确定性、无副作用
"""

from __future__ import annotations

from typing import Optional

_DIMENSIONS = ("carbon", "cost", "time")
_UNIFORM = 1.0 / 3.0


def _normalize(weights: dict) -> dict:
    """归一化为和=1；全零/非正回退均匀 1/3。"""
    clean = {k: max(0.0, float(v)) for k, v in weights.items()}
    total = sum(clean.values())
    if total <= 0:
        return {k: _UNIFORM for k in clean}
    return {k: v / total for k, v in clean.items()}


def fuse_weights(
    profile_weights: dict,
    explicit_weights: Optional[dict] = None,
) -> dict:
    """融合画像权重与单轮显式偏好（3 维向后兼容版）。

    6 维融合请使用 ``fuse_weights_6d()``。

    Args:
        profile_weights: 画像派生的归一化权重，如 ``{"carbon": 0.3, "cost": 0.5, "time": 0.2}``。
        explicit_weights: 单轮显式偏好，None 或缺失维度保留画像值。
            如 ``{"carbon": 0.8, "cost": None, "time": 0.1}``。

    Returns:
        归一化后的 ``{"carbon": ..., "cost": ..., "time": ...}``，和≈1.0。
    """
    explicit = explicit_weights or {}
    merged: dict = {}

    for dim in _DIMENSIONS:
        exp_val = explicit.get(dim)
        if exp_val is not None:
            merged[dim] = float(exp_val)
        else:
            merged[dim] = float(profile_weights.get(dim, _UNIFORM))

    return _normalize(merged)


# ---------------------------------------------------------------------------
# 6-Dimensional Weight Fusion
# ---------------------------------------------------------------------------

_DIMENSIONS_6D = ("carbon", "cost", "distance", "availability", "time", "satisfaction")
_UNIFORM_6D = 1.0 / len(_DIMENSIONS_6D)


def fuse_weights_6d(
    profile_weights: dict,
    rl_weights: Optional[dict] = None,
    explicit_weights: Optional[dict] = None,
) -> dict:
    """融合画像、RL 策略、单轮显式偏好（6 维版）。

    三级优先级（每维度独立判断）：
    1. explicit 不为 None → 使用 explicit
    2. rl 不为 None → 使用 rl
    3. 否则 → 使用 profile

    结果归一化为和≈1.0。

    Args:
        profile_weights: 画像派生权重（始终存在，全部 6 维）。
        rl_weights: RL 策略权重（可选，可为 None 或部分）。
        explicit_weights: 单轮显式偏好（可选，可为 None 或部分，None 表示未表达）。

    Returns:
        归一化后的 6 维权重 dict。
    """
    explicit = explicit_weights or {}
    rl = rl_weights or {}
    merged: dict = {}

    for dim in _DIMENSIONS_6D:
        exp_val = explicit.get(dim)
        rl_val = rl.get(dim)
        prof_val = profile_weights.get(dim, _UNIFORM_6D)

        if exp_val is not None:
            merged[dim] = float(exp_val)
        elif rl_val is not None:
            merged[dim] = float(rl_val)
        else:
            merged[dim] = float(prof_val)

    # Normalize
    clean = {k: max(0.0, float(v)) for k, v in merged.items()}
    total = sum(clean.values())
    if total <= 0:
        return {k: _UNIFORM_6D for k in clean}
    return {k: v / total for k, v in clean.items()}
