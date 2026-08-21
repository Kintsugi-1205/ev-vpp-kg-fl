"""carbon_trust.credit.points.points_audit_service 单元测试。"""
from __future__ import annotations

import pytest

from carbon_trust.credit.points.points_audit_service import (
    GREEN_RATE,
    SHIFT_RATE,
    PointsAuditError,
    PointsAuditService,
)


def _records(n: int = 5) -> list[dict]:
    return [
        {"session_id": f"sess_{i:04d}",
         "reduction": {"saved_co2_kg": 0.5 + i * 0.1},
         "credit": {"type": "A_green" if i % 2 == 0 else "B_shift"},
         "receipt_hash": f"r{i}", "ledger_block_index": i}
        for i in range(n)
    ]


def test_conservation_zero(tmp_path) -> None:
    service = PointsAuditService(_records(), tmp_path)
    result = service.run()
    assert result.conservation_status == "PASS"
    assert result.conservation_error == 0.0


def test_green_shift_rates(tmp_path) -> None:
    service = PointsAuditService(_records(), tmp_path)
    result = service.run()
    assert result.grade_stats["A_green"]["rate"] == GREEN_RATE
    assert result.grade_stats["B_shift"]["rate"] == SHIFT_RATE
    assert result.grade_stats["A_green"]["count"] > 0
    assert result.grade_stats["B_shift"]["count"] > 0


def test_points_rule(tmp_path) -> None:
    # 0.5 kg green => 75 points (0.5 * 150)
    service = PointsAuditService(_records(), tmp_path)
    result = service.run()
    # 验证第一笔：sess_0000, A_green, 0.5kg => 75分
    assert result.total_points_issued == pytest.approx(0.5 * 150 + 0.6 * 80 + 0.7 * 150 + 0.8 * 80 + 0.9 * 150)


def test_empty_records_raises(tmp_path) -> None:
    with pytest.raises(PointsAuditError):
        PointsAuditService([], tmp_path)


def test_duplicate_register_blocked(tmp_path) -> None:
    service = PointsAuditService(_records(), tmp_path)
    result = service.run()
    duplicate = [a for a in result.attacks if a["attack"] == "duplicate_register"]
    assert duplicate and duplicate[0]["blocked"] is True
