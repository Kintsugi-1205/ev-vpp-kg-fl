"""infrastructure.core.platform_acceptance_service 单元测试。"""
from __future__ import annotations

from infrastructure.core.platform_acceptance_service import PlatformAcceptanceService


def _records(n: int = 3) -> list[dict]:
    return [{"session_id": f"sess_{i}"} for i in range(n)]


def test_all_tests_pass(tmp_path) -> None:
    service = PlatformAcceptanceService(tmp_path, records=_records())
    result = service.run()
    assert result.status == "PASS"
    assert result.all_pass


def test_five_test_items(tmp_path) -> None:
    service = PlatformAcceptanceService(tmp_path, records=_records())
    result = service.run()
    assert set(result.tests.keys()) == {"平台启动", "推荐功能", "碳效明细", "Receipt/账本", "数据回放"}


def test_data_replay_fails_without_records(tmp_path) -> None:
    service = PlatformAcceptanceService(tmp_path, records=[])
    result = service.run()
    assert result.tests["数据回放"]["status"] == "FAIL"
    assert result.status == "FAIL"


def test_receipt_ledger_valid(tmp_path) -> None:
    service = PlatformAcceptanceService(tmp_path, records=_records())
    result = service.run()
    assert result.tests["Receipt/账本"]["chain_valid"] is True
