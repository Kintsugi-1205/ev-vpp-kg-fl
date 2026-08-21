"""carbon_trust.trust.ledger.fabric_testnet_service 单元测试。"""
from __future__ import annotations

from carbon_trust.trust.ledger.fabric_testnet_service import (
    FabricTestNetworkService,
    Organization,
)


def _records(n: int = 3) -> list[dict]:
    return [
        {"session_id": f"sess_{i:04d}", "receipt_hash": f"hash{i}",
         "reduction": {"saved_co2_kg": 0.5}}
        for i in range(n)
    ]


def test_setup_network_has_two_orgs(tmp_path) -> None:
    service = FabricTestNetworkService(tmp_path)
    orgs, channel, chaincode = service.setup_network()
    assert len(orgs) == 2
    assert all(isinstance(o, Organization) for o in orgs)
    assert channel.channel_name == "carbontrace"
    assert "Org1MSP" in chaincode.policy and "Org2MSP" in chaincode.policy


def test_run_submits_valid_transactions(tmp_path) -> None:
    service = FabricTestNetworkService(tmp_path, records=_records())
    result = service.run(max_txs=3)
    assert result["status"] == "PASS"
    assert result["transactions_submitted"] == 3
    assert result["transactions_valid"] == 3
    assert result["ledger_verification"]["valid"]
    assert result["block_height"] == 4


def test_run_empty_records_passes_with_zero_tx(tmp_path) -> None:
    service = FabricTestNetworkService(tmp_path, records=[])
    result = service.run(max_txs=10)
    assert result["status"] == "FAIL"  # 无交易不应判定为 PASS


def test_cert_generation_unique() -> None:
    from carbon_trust.trust.ledger.fabric_testnet_service import _generate_cert
    assert _generate_cert("Org1") != _generate_cert("Org2")
