"""T3-3 减排→积分转换测试（Phase 23C；碳普惠口径修订版）。

等级折减只在 grading 发生一次（credited_kg 已含信用因子），
conversion 只做线性换算 + 单笔封顶。
"""
from __future__ import annotations

from carbon_trust.credit.points.conversion import (
    MAX_POINTS_PER_SESSION,
    RATE_PER_KG,
    carbon_to_points,
)


class TestSingleDiscount:
    def test_no_second_grade_discount(self):
        # 同样的核销减排量 → 同样的积分（等级差异已折进 credited_kg）
        assert carbon_to_points(5.0, "A") == carbon_to_points(5.0, "C")

    def test_rate_per_kg(self):
        assert carbon_to_points(5.0, "A") == int(5.0 * RATE_PER_KG)


class TestSessionCap:
    def test_capped_at_max(self):
        # 大额单笔（如 999 kg）被封顶，防刷分
        assert carbon_to_points(999.0, "A") == MAX_POINTS_PER_SESSION

    def test_below_cap_untouched(self):
        assert carbon_to_points(8.3, "A") == 83

    def test_custom_cap(self):
        assert carbon_to_points(999.0, "A", max_points=50) == 50


class TestEdgeCases:
    def test_zero_kg_zero_points(self):
        assert carbon_to_points(0.0, "A") == 0

    def test_negative_kg_zero_points(self):
        assert carbon_to_points(-5.0, "A") == 0


class TestLinearity:
    def test_linear_in_kg_below_cap(self):
        p1 = carbon_to_points(2.0, "A")
        p2 = carbon_to_points(4.0, "A")
        assert p2 == 2 * p1

    def test_returns_int(self):
        assert isinstance(carbon_to_points(3.3, "B"), int)

    def test_custom_rate(self):
        base = carbon_to_points(4.0, "A", rate_per_kg=10.0)
        doubled = carbon_to_points(4.0, "A", rate_per_kg=20.0)
        assert doubled == 2 * base
