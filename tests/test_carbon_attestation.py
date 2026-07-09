from __future__ import annotations

import pytest

from ev_vpp.carbon.sessions import create_session_from_input, hash_subject
from ev_vpp.governance import carbon_attestation as service
from ev_vpp.governance.ledger import BlockchainLedger


def test_charging_session_calculation_and_hash():
    session = create_session_from_input(
        vehicle_id="EV001",
        station_id="ST-1",
        charge_kwh=18.5,
        green_energy_ratio=0.72,
        grid_ci_g_per_kwh=315,
        session_id="CS-1",
        started_at="2026-06-16T08:00:00+00:00",
    )

    assert session.vehicle_hash == hash_subject("EV001")
    assert session.carbon_kg == 5.8275
    assert session.baseline_carbon_kg == 10.545
    assert session.carbon_reduction_kg == 4.7175
    assert session.carbon_credit == 47.175
    assert "EV001" not in session.to_public_payload().values()


def test_charging_session_input_validation():
    with pytest.raises(ValueError):
        create_session_from_input(vehicle_id="EV001", station_id="ST-1", charge_kwh=0, green_energy_ratio=0.5, grid_ci_g_per_kwh=300)
    with pytest.raises(ValueError):
        create_session_from_input(vehicle_id="EV001", station_id="ST-1", charge_kwh=1, green_energy_ratio=1.5, grid_ci_g_per_kwh=300)
    with pytest.raises(ValueError):
        create_session_from_input(vehicle_id="EV001", station_id="ST-1", charge_kwh=1, green_energy_ratio=0.5, grid_ci_g_per_kwh=-1)


def test_carbon_attestation_service_outputs(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "LEDGER_DIR", tmp_path / "ledgers")
    monkeypatch.setattr(service, "REPORT_DIR", tmp_path / "reports")

    init_result = service.init_demo(seed=1, count=2, reset=True)
    assert init_result["records_created"] == 2
    assert (tmp_path / "ledgers" / "carbon_attestation_ledger.jsonl").exists()
    assert (tmp_path / "reports" / "carbon_attestation_report.html").exists()
    assert service.verify_payload()["valid"] is True

    add_result = service.add_attestation(
        vehicle_id="EV009",
        station_id="ST-X",
        charge_kwh=10,
        green_energy_ratio=0.3,
        grid_ci_g_per_kwh=400,
        session_id="CS-X",
        started_at="2026-06-16T09:00:00+00:00",
    )
    assert add_result["session"]["session_id"] == "CS-X"
    assert service.build_summary(service.records_payload(), service.verify_payload())["record_count"] == 3

    tamper_result = service.tamper_demo()
    assert tamper_result["valid"] is False


def test_ledger_detailed_verification_and_tamper_copy(tmp_path):
    ledger = BlockchainLedger(str(tmp_path / "ledger.jsonl"))
    ledger.append_transaction("CARBON_FOOTPRINT", {"carbon_kg": 1.2})
    assert ledger.verify_chain_result().valid is True

    result = ledger.create_tampered_copy(tmp_path / "tampered.jsonl")
    assert result.valid is False
    assert result.reason == "block hash mismatch"
