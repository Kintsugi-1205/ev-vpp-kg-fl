"""仪表盘数据导出 — 聚合积分/信用账本为前端可视 JSON（Phase 23E, T5-1）。

位于顶层 api/（组合层，可依赖 credit/），按路径读取 append-only JSONL，
产出静态仪表盘（out/dashboard/index.html）消费的 dashboard.json。

呈现「减排→积分→兑换→再激励」闭环，支撑 KPI 用户满意度证据。
纯函数聚合，空数据不崩，schema 稳定。
"""
from __future__ import annotations

import json
import os

from carbon_trust.credit.points.points_ledger import PointsLedger

# 减排-收益-再减排 激励闭环的 4 个节点
_INCENTIVE_LOOP = (
    {"node": "reduce", "label": "绿色充电减排", "source": "carbon_accounting"},
    {"node": "earn", "label": "碳积分发放", "source": "credit_contract"},
    {"node": "redeem", "label": "跨场景兑换", "source": "redemption_catalog"},
    {"node": "reengage", "label": "再激励充电", "source": "proactive_engine"},
)


def build_dashboard_data(
    user: str,
    points_ledger_path: str,
    credit_records: list = None,
) -> dict:
    """聚合用户的碳效仪表盘数据。

    Args:
        user: 用户标识（明文，内部由账本匿名化匹配）。
        points_ledger_path: 积分账本 JSONL 路径。
        credit_records: 可选的信用记录列表（含 credited_kg/grade），用于碳趋势与分级分布。

    Returns:
        稳定 schema 的 dict，可直接 json 序列化。
    """
    ledger = PointsLedger(points_ledger_path)
    history = ledger.history(user)
    balance = ledger.balance(user)

    redemptions = [e for e in history if e.get("kind") == "redeem"]
    issuances = [e for e in history if e.get("kind") == "issue"]

    records = credit_records or []
    reduction_total = round(sum(float(r.get("credited_kg", 0.0)) for r in records), 4)
    grade_distribution = _grade_distribution(records)
    carbon_timeline = _carbon_timeline(records, issuances)

    return {
        "user": user,
        "points_balance": balance,
        "carbon_timeline": carbon_timeline,
        "reduction_total_kg": reduction_total,
        "grade_distribution": grade_distribution,
        "redemptions": redemptions,
        "incentive_loop": [dict(n) for n in _INCENTIVE_LOOP],
    }


def export_dashboard_json(
    user: str,
    out_path: str,
    points_ledger_path: str,
    credit_records: list = None,
) -> dict:
    """构建并写出 dashboard.json，返回写入的数据。"""
    data = build_dashboard_data(user, points_ledger_path, credit_records)
    parent = os.path.dirname(out_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(out_path, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return data


def _grade_distribution(records: list) -> dict:
    dist = {"A": 0, "B": 0, "C": 0}
    for r in records:
        grade = r.get("grade")
        if grade in dist:
            dist[grade] += 1
    return dist


def _carbon_timeline(records: list, issuances: list) -> list:
    """碳减排时间线：每条信用记录一个点（无记录则用积分发放近似）。"""
    if records:
        return [
            {
                "ref": r.get("credit_id", f"rec-{i}"),
                "reduction_kg": round(float(r.get("credited_kg", 0.0)), 4),
                "grade": r.get("grade", "N/A"),
            }
            for i, r in enumerate(records)
        ]
    return [
        {"ref": e.get("ref", f"iss-{i}"), "points": e.get("delta", 0), "grade": "N/A"}
        for i, e in enumerate(issuances)
    ]
