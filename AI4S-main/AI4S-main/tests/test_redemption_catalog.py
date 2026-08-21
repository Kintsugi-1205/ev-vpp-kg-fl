"""T3-4 跨场景兑换目录测试（Phase 23C）。"""
from __future__ import annotations

from carbon_trust.credit.points.redemption_catalog import (
    CATEGORIES,
    can_afford,
    get_catalog,
    get_item,
)


class TestCatalog:
    def test_catalog_non_empty(self):
        assert len(get_catalog()) > 0

    def test_all_three_categories_present(self):
        cats = {item["category"] for item in get_catalog()}
        assert {"charging", "parking", "shopping"}.issubset(cats)

    def test_categories_constant_matches(self):
        assert set(CATEGORIES) == {"charging", "parking", "shopping"}

    def test_items_have_required_fields(self):
        for item in get_catalog():
            assert {"item_id", "name", "cost_points", "category"} <= set(item)
            assert isinstance(item["cost_points"], int)
            assert item["cost_points"] > 0


class TestGetItem:
    def test_get_existing_item(self):
        first = get_catalog()[0]
        assert get_item(first["item_id"]) == first

    def test_get_missing_item_none(self):
        assert get_item("does-not-exist") is None


class TestCanAfford:
    def test_sufficient_balance(self):
        item = get_catalog()[0]
        assert can_afford(item["cost_points"], item["item_id"]) is True

    def test_insufficient_balance(self):
        item = get_catalog()[0]
        assert can_afford(item["cost_points"] - 1, item["item_id"]) is False

    def test_unknown_item_not_affordable(self):
        assert can_afford(10_000_000, "does-not-exist") is False
