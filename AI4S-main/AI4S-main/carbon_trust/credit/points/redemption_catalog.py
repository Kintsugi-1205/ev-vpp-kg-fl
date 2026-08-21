"""跨场景兑换目录（Phase 23C, T3-4）。

碳积分跨场景消费（KPI 考核项）：充电折扣 / 停车 / 购物。
目录为模块常量，标注可迁移至 config（academic 零运维，暂内联）。
"""
from __future__ import annotations

CATEGORIES = ("charging", "parking", "shopping")

# 默认兑换目录：item_id / name / cost_points / category
_CATALOG = (
    {"item_id": "charge_5kwh", "name": "充电 5 度抵扣券", "cost_points": 200, "category": "charging"},
    {"item_id": "charge_free_session", "name": "单次充电服务费减免", "cost_points": 500, "category": "charging"},
    {"item_id": "parking_2h", "name": "停车 2 小时券", "cost_points": 150, "category": "parking"},
    {"item_id": "parking_day", "name": "全天停车券", "cost_points": 400, "category": "parking"},
    {"item_id": "shop_coffee", "name": "便利店咖啡兑换", "cost_points": 120, "category": "shopping"},
    {"item_id": "shop_voucher_10", "name": "10 元购物代金券", "cost_points": 300, "category": "shopping"},
)


def get_catalog() -> list:
    """返回兑换目录（每次返回新列表，调用方不可改原始常量）。"""
    return [dict(item) for item in _CATALOG]


def get_item(item_id: str):
    """按 item_id 取兑换项；未命中返回 None。"""
    for item in _CATALOG:
        if item["item_id"] == item_id:
            return dict(item)
    return None


def can_afford(balance: int, item_id: str) -> bool:
    """余额是否足够兑换该项；未知项返回 False。"""
    item = get_item(item_id)
    if item is None:
        return False
    return balance >= item["cost_points"]
