"""T6-1 建设任务三 端到端集成测试（Phase 23F）。

把 P0 全链路串成一条可验证的故事：
  碳核算(信用记录) → 上链(Merkle 块账本) → verify(链完整性)
  → 零知识断言(绿电达标不泄露精确值) → 积分发放(减排→积分)
  → 跨场景兑换(充电/停车/购物) → 导出仪表盘 dashboard.json

这条链一旦全绿，即证明各模块协同工作、可端到端追溯。
"""
from __future__ import annotations

import json

import pytest

from infrastructure.api.dashboard_data import export_dashboard_json
from carbon_trust.credit.anti_double_count import generate_unique_credit_id
from carbon_trust.credit.contract.credit_contract import CreditContract
from carbon_trust.credit.points.conversion import carbon_to_points
from carbon_trust.credit.points.points_ledger import PointsLedger
from carbon_trust.credit.points.points_service import PointsService
from carbon_trust.trust.ledger.anchor import anchor_credit_records
from carbon_trust.trust.verify import verify_chain_file
from carbon_trust.trust.zkp.zk_assertion import (
    create_zk_green_ratio_assertion,
    verify_zk_green_ratio_assertion,
)

TS = "2026-06-15T12:00:00+00:00"


@pytest.mark.integration
def test_task3_full_chain(tmp_path):
    user = "alice@example.com"
    green_ratio = 0.82
    credited_kg = 25.0
    grade = "A"

    # ---- 1. 碳核算：生成信用记录 ----
    record = generate_unique_credit_id(
        episode_id=42, scenario="Office", accounting_date="2026-06-15", user_id=user
    )
    rec_dict = {
        "credit_id": record.credit_id,
        "credited_kg": credited_kg,
        "grade": grade,
        "scenario": record.scenario,
    }

    # ---- 2. 上链：锚定到 Merkle 块账本 ----
    chain_path = str(tmp_path / "chain.jsonl")
    anchor_info = anchor_credit_records([rec_dict], chain_path, timestamp=TS)
    assert anchor_info["block_index"] == 1
    assert anchor_info["leaf_count"] == 1

    # ---- 3. verify：链完整性可独立验证 ----
    chain_result = verify_chain_file(chain_path)
    assert chain_result["valid"] is True
    assert chain_result["broken_index"] is None

    # ---- 4. 零知识断言：绿电达标不泄露精确值 ----
    zk = create_zk_green_ratio_assertion(green_ratio, threshold=0.30, episode_id=42)
    assert zk["can_prove"] is True
    assert verify_zk_green_ratio_assertion(zk) is True
    assert str(round(green_ratio * 1000)) not in (zk["statement"] or "")

    # ---- 5. 积分发放：减排 → 积分（软饱和封顶 <100，大额兑换靠多次低碳充电累积）----
    points = carbon_to_points(credited_kg, grade)
    assert points > 0
    points_path = str(tmp_path / "points.jsonl")
    ledger = PointsLedger(points_path)
    contract = CreditContract(ledger)
    # 三次行程分别入账（不同 ref）累积至可兑换额度：软饱和封顶后单笔恒 <100，
    # 需多次低碳充电累积才够兑换 200 分档位（体现「长期激励靠多次累积」）
    for i in range(3):
        res = contract.issue(user, points, source="carbon", ref=f"{record.credit_id}:t{i}")
        assert res.success is True
    assert contract.balance(user) == points * 3

    # ---- 6. 跨场景兑换：充电折扣 ----
    service = PointsService(contract)
    redeem = service.redeem(user, "charge_5kwh", ref=f"{record.credit_id}:rd")
    assert redeem["success"] is True
    assert redeem["data"]["balance_after"] == points * 3 - 200

    # ---- 7. 导出仪表盘 dashboard.json ----
    out = str(tmp_path / "dashboard" / "dashboard.json")
    data = export_dashboard_json(user, out, points_ledger_path=points_path, credit_records=[rec_dict])
    with open(out) as f:
        loaded = json.load(f)
    assert loaded["points_balance"] == points * 3 - 200
    assert loaded["reduction_total_kg"] == credited_kg
    assert loaded["grade_distribution"]["A"] == 1
    assert len(loaded["redemptions"]) == 1
    assert len(loaded["incentive_loop"]) == 4


@pytest.mark.integration
def test_tampered_chain_detected_end_to_end(tmp_path):
    """端到端篡改检测：上链后改动块 → verify 失败并定位。"""
    chain_path = str(tmp_path / "chain.jsonl")
    anchor_credit_records([{"credit_id": "CREDIT-X", "credited_kg": 5.0}], chain_path, timestamp=TS)

    # 篡改块账本
    lines = []
    with open(chain_path) as f:
        for line in f:
            obj = json.loads(line)
            if obj["index"] == 1:
                obj["payload_hashes"] = ["0" * 64]
            lines.append(json.dumps(obj))
    with open(chain_path, "w") as f:
        f.write("\n".join(lines) + "\n")

    result = verify_chain_file(chain_path)
    assert result["valid"] is False
    assert result["broken_index"] == 1
