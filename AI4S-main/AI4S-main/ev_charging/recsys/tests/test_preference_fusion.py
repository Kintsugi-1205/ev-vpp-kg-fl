"""P3-3 测试：画像权重 vs 单轮显式偏好融合规则（里程碑 D2）。

DoD:
- 三维全显式 → 用显式值，忽略画像
- 无显式(全 None) → 用画像值
- carbon 显式 + cost/time 画像（部分融合）
- 同输入同输出（确定性）
- 空画像 + 空显式 → 均匀 1/3
- 返回值之和 ≈ 1.0
"""

from __future__ import annotations

import pytest

from ev_charging.recsys.preference_fusion import fuse_weights


@pytest.mark.unit
def test_all_explicit_overrides_profile():
    """三维全显式 → 用显式值，忽略画像。"""
    profile = {"carbon": 0.3, "cost": 0.5, "time": 0.2}
    explicit = {"carbon": 0.8, "cost": 0.1, "time": 0.1}
    result = fuse_weights(profile, explicit)
    assert result["carbon"] == pytest.approx(0.8, abs=1e-6)
    assert result["cost"] == pytest.approx(0.1, abs=1e-6)
    assert result["time"] == pytest.approx(0.1, abs=1e-6)


@pytest.mark.unit
def test_no_explicit_uses_profile():
    """无显式(全 None) → 用画像值。"""
    profile = {"carbon": 0.3, "cost": 0.5, "time": 0.2}
    explicit = {"carbon": None, "cost": None, "time": None}
    result = fuse_weights(profile, explicit)
    assert result["carbon"] == pytest.approx(0.3, abs=1e-6)
    assert result["cost"] == pytest.approx(0.5, abs=1e-6)
    assert result["time"] == pytest.approx(0.2, abs=1e-6)


@pytest.mark.unit
def test_partial_explicit_merges():
    """carbon 显式 + cost/time 画像（部分融合）。"""
    profile = {"carbon": 0.3, "cost": 0.5, "time": 0.2}
    explicit = {"carbon": 0.8, "cost": None, "time": 0.1}
    result = fuse_weights(profile, explicit)
    # carbon=0.8(explicit), cost=0.5(profile), time=0.1(explicit) → 总和 1.4 → 归一化
    # carbon=0.8/1.4, cost=0.5/1.4, time=0.1/1.4
    total = 0.8 + 0.5 + 0.1
    assert result["carbon"] == pytest.approx(0.8 / total, abs=1e-6)
    assert result["cost"] == pytest.approx(0.5 / total, abs=1e-6)
    assert result["time"] == pytest.approx(0.1 / total, abs=1e-6)


@pytest.mark.unit
def test_deterministic():
    """同输入同输出（无随机性）。"""
    profile = {"carbon": 0.3, "cost": 0.5, "time": 0.2}
    explicit = {"carbon": 0.6, "cost": None, "time": 0.1}
    r1 = fuse_weights(profile, explicit)
    r2 = fuse_weights(profile, explicit)
    assert r1 == r2


@pytest.mark.unit
def test_empty_both_returns_default():
    """空画像 + 空显式 → 均匀 1/3。"""
    profile: dict = {}
    explicit: dict = {}
    result = fuse_weights(profile, explicit)
    third = 1.0 / 3.0
    assert result["carbon"] == pytest.approx(third, abs=1e-6)
    assert result["cost"] == pytest.approx(third, abs=1e-6)
    assert result["time"] == pytest.approx(third, abs=1e-6)


@pytest.mark.unit
def test_result_normalized():
    """返回值之和 ≈ 1.0。"""
    profile = {"carbon": 0.2, "cost": 0.3, "time": 0.5}
    explicit = {"carbon": 0.9, "cost": None, "time": 0.4}
    result = fuse_weights(profile, explicit)
    total = sum(result.values())
    assert total == pytest.approx(1.0, abs=1e-9)
