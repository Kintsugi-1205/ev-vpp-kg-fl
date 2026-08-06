from __future__ import annotations

from ev_vpp.governance.contract import DataUsagePolicy, GovernanceContract
from ev_vpp.governance.ledger import BlockchainLedger
from ev_vpp.dispatch.policy import CarbonAwareDispatchPolicy
from ev_vpp.dispatch.state import DispatchCandidate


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


def test_dispatch_rule_layer_fails_closed_on_v2g_soc():
    candidate = DispatchCandidate(
        episode_key="E1", vpp_id="VPP_A", flexible_probability=0.99, flex_margin_h=1.0,
        v2g_available_energy_kwh=10, rated_power_kw=20,
        current_soc_percent=50, minimum_departure_soc_percent=40,
        projected_soc_after_discharge_percent=30, owner_authorized=True,
    )
    decision = CarbonAwareDispatchPolicy().decide(
        candidate, has_priority=True, grid_ci_g_per_kwh=700,
    )
    assert decision.enter_v2g_pool is False
    assert decision.reason.startswith("rule_blocked:")
