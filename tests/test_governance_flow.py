from __future__ import annotations

from ev_vpp.governance.contract import DataUsagePolicy, GovernanceContract
from ev_vpp.governance.ledger import BlockchainLedger


def test_governance_priority_mask_and_attestation(tmp_path):
    contract = GovernanceContract(
        capacity_threshold=100.0,
        quality_threshold=0.8,
        ledger=BlockchainLedger(str(tmp_path / "ledger.jsonl")),
    )
    policy = DataUsagePolicy(
        scope="training and carbon accounting",
        retention_days=30,
        allow_model_training=True,
        allow_carbon_accounting=True,
    )
    contract.register_data_usage_policy("VPP_A", policy)
    contract.verify_and_record("VPP_A", 120.0, 0.9)
    contract.verify_and_record("VPP_B", 80.0, 0.95)
    attestation = contract.attest_record(
        record_type="carbon_accounting",
        subject_id="VPP_A",
        payload={"carbon_kg": 1.2},
        source="test",
        permission_scope="audit",
    )

    assert contract.emit_priority_mask(["VPP_A", "VPP_B"]) == [1, 0]
    assert attestation.data_hash
    assert contract.ledger.verify_chain()
