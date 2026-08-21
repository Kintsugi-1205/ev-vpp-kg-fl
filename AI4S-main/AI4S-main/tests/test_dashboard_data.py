"""T5-1 仪表盘数据导出测试（Phase 23E）。

按路径聚合积分账本/信用注册表→dashboard.json：碳趋势/减排/积分余额/分级/兑换。
纯函数；空数据不崩；schema 稳定。
"""
from __future__ import annotations

import json

import pytest

from infrastructure.api.dashboard_data import build_dashboard_data, export_dashboard_json
from carbon_trust.credit.contract.credit_contract import CreditContract
from carbon_trust.credit.points.points_ledger import PointsLedger

_REQUIRED_KEYS = {
    "user",
    "points_balance",
    "carbon_timeline",
    "reduction_total_kg",
    "grade_distribution",
    "redemptions",
    "incentive_loop",
}


@pytest.fixture
def points_path(tmp_path):
    path = str(tmp_path / "points.jsonl")
    ledger = PointsLedger(path)
    contract = CreditContract(ledger)
    contract.issue("alice", 300, source="carbon", ref="ep-1")
    contract.issue("alice", 200, source="carbon", ref="ep-2")
    contract.redeem("alice", 150, item="charge_5kwh", ref="rd-1")
    return path


class TestBuildDashboardData:
    def test_schema_stable(self, points_path):
        data = build_dashboard_data("alice", points_ledger_path=points_path)
        assert _REQUIRED_KEYS <= set(data)

    def test_balance_reflected(self, points_path):
        data = build_dashboard_data("alice", points_ledger_path=points_path)
        assert data["points_balance"] == 300 + 200 - 150

    def test_redemptions_listed(self, points_path):
        data = build_dashboard_data("alice", points_ledger_path=points_path)
        assert len(data["redemptions"]) == 1
        assert data["redemptions"][0]["delta"] == -150

    def test_incentive_loop_has_four_nodes(self, points_path):
        data = build_dashboard_data("alice", points_ledger_path=points_path)
        # 减排→积分→兑换→再激励 闭环 4 节点
        assert len(data["incentive_loop"]) == 4


class TestEmptyData:
    def test_missing_ledger_does_not_crash(self, tmp_path):
        data = build_dashboard_data("nobody", points_ledger_path=str(tmp_path / "none.jsonl"))
        assert data["points_balance"] == 0
        assert data["redemptions"] == []
        assert _REQUIRED_KEYS <= set(data)


class TestExport:
    def test_export_writes_json(self, points_path, tmp_path):
        out = str(tmp_path / "dashboard.json")
        export_dashboard_json("alice", out, points_ledger_path=points_path)
        with open(out) as f:
            loaded = json.load(f)
        assert loaded["points_balance"] == 350
