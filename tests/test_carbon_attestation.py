from __future__ import annotations

import json

import pytest

from ev_vpp.carbon.sessions import create_session_from_input, hash_subject
from ev_vpp.governance import carbon_attestation as service
from ev_vpp.governance import carbon_attestation_ui as ui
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
    assert session.baseline_carbon_kg == 9.8161
    assert session.carbon_reduction_kg == 3.9886
    assert session.carbon_points == 28.793693
    assert session.carbon_credit == session.carbon_points
    assert session.credit_policy_version == "ev-vpp-carbon-v2"
    assert session.data_quality_factor == 0.6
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
    report_path = tmp_path / "reports" / "carbon_attestation_report.html"
    assert report_path.exists()
    assert (tmp_path / "reports" / "assets" / "chart.umd.min.js").exists()
    report_html = report_path.read_text(encoding="utf-8")
    assert 'id="trendChart"' in report_html
    assert 'id="compositionChart"' in report_html
    assert 'id="efficiencyChart"' in report_html
    assert 'id="ledgerFlow"' in report_html
    assert 'id="initialRecords" type="application/json"' in report_html
    assert 'src="assets/chart.umd.min.js"' in report_html
    assert 'class="hero-shell section-block"' in report_html
    assert 'class="section-nav"' in report_html
    assert "min-width: 1440px" in report_html
    assert "@media (max-width" not in report_html
    assert "animation: false" in report_html
    assert report_html.index('id="carbon"') < report_html.index('id="stations"')
    assert report_html.index('id="stations"') < report_html.index('id="trust"')
    assert report_html.index('id="trust"') < report_html.index('id="records"')
    assert 'id="input"' not in report_html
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
    with pytest.raises(ValueError, match="duplicate carbon attestation"):
        service.add_attestation(
            vehicle_id="EV009",
            station_id="ST-X",
            charge_kwh=10,
            green_energy_ratio=0.3,
            grid_ci_g_per_kwh=400,
            session_id="CS-X",
        )

    service.add_attestation(
        vehicle_id="EV010",
        station_id="ST-X",
        charge_kwh=10,
        green_energy_ratio=0.5,
        grid_ci_g_per_kwh=300,
        session_id="CS-GREEN-1",
        certified_green_ratio=0.5,
        green_certificate_id="GEC-001",
        green_certificate_retired=True,
        green_certificate_time_matched=True,
    )
    with pytest.raises(ValueError, match="green certificate already used"):
        service.add_attestation(
            vehicle_id="EV011",
            station_id="ST-Y",
            charge_kwh=8,
            green_energy_ratio=0.5,
            grid_ci_g_per_kwh=280,
            session_id="CS-GREEN-2",
            certified_green_ratio=0.5,
            green_certificate_id="GEC-001",
            green_certificate_retired=True,
            green_certificate_time_matched=True,
        )

    tamper_result = service.tamper_demo()
    assert tamper_result["valid"] is False
    assert tamper_result["trace"]["payload_field"] == "carbon_kg"
    assert tamper_result["trace"]["after_value"] == pytest.approx(
        tamper_result["trace"]["before_value"] + 1.0
    )
    assert tamper_result["trace"]["stored_hash_matches"] is False
    assert tamper_result["trace"]["official_verification"]["valid"] is True
    assert tamper_result["trace"]["tampered_verification"]["valid"] is False

    record_count = service.build_summary(service.records_payload(), service.verify_payload())["record_count"]
    random_result = service.add_random_attestation(seed=20260710)
    assert random_result["session"]["session_id"].startswith("CS-SYN-")
    assert random_result["generation"]["source"] == "charging_session_generator"
    assert random_result["verification"]["valid"] is True
    assert service.build_summary(service.records_payload(), service.verify_payload())["record_count"] == record_count + 1
    offchain = json.loads((tmp_path / "reports" / "sample_charging_data.json").read_text(encoding="utf-8"))
    assert offchain[-1]["session_id"] == random_result["session"]["session_id"]


def test_ledger_detailed_verification_and_tamper_copy(tmp_path):
    ledger = BlockchainLedger(str(tmp_path / "ledger.jsonl"))
    ledger.append_transaction("CARBON_FOOTPRINT", {"carbon_kg": 1.2})
    assert ledger.verify_chain_result().valid is True

    result = ledger.create_tampered_copy(tmp_path / "tampered.jsonl")
    assert result.valid is False
    assert result.reason == "block hash mismatch"


def test_tamper_trace_preserves_official_ledger_and_rejects_empty_carbon_ledger(tmp_path):
    ledger_path = tmp_path / "ledger.jsonl"
    ledger = BlockchainLedger(str(ledger_path))
    original = ledger_path.read_text(encoding="utf-8")

    with pytest.raises(ValueError, match="no carbon attestation records"):
        ledger.create_tampered_copy_trace(tmp_path / "empty-tampered.jsonl")

    ledger.append_transaction(
        "CARBON_FOOTPRINT",
        {"session_id": "CS-TRACE", "carbon_kg": 2.5},
    )
    original = ledger_path.read_text(encoding="utf-8")
    result = ledger.create_tampered_copy_trace(tmp_path / "tampered.jsonl")

    assert ledger_path.read_text(encoding="utf-8") == original
    assert result["valid"] is False
    assert result["block_index"] == 1
    assert result["trace"]["session_id"] == "CS-TRACE"
    assert result["trace"]["before_value"] == 2.5
    assert result["trace"]["after_value"] == 3.5
    assert result["trace"]["stored_hash"] != result["trace"]["recomputed_hash"]


def test_empty_report_contains_visual_empty_states(tmp_path):
    report_path = tmp_path / "carbon_attestation_report.html"
    summary = {
        "record_count": 0,
        "total_charge_kwh": 0,
        "total_carbon_kg": 0,
        "total_carbon_reduction_kg": 0,
        "total_carbon_credit": 0,
        "chain_verification": {"valid": True, "reason": "ledger chain is valid"},
    }

    service.write_html_report(report_path, summary, [])

    report_html = report_path.read_text(encoding="utf-8")
    assert "暂无碳效构成数据" in report_html
    assert "暂无站点效率数据" in report_html
    assert "暂无区块记录" in report_html
    assert 'id="compositionChart"' in report_html
    assert 'id="ledgerFlow"' in report_html


def test_live_page_contains_desktop_navigation_and_accessible_form():
    html = ui.build_page(
        title="Live carbon attestation",
        subtitle="Live demo",
        records=[],
        summary={},
        mode="live",
        chart_src="/assets/chart.umd.min.js",
    )

    assert '<a href="#input">现场录入</a>' in html
    assert '<section class="panel input-panel section-block" id="input">' in html
    assert 'class="form-grid primary-fields"' in html
    assert '<label for="vehicle_id">车辆 ID</label>' in html
    assert 'aria-live="polite"' in html
    assert 'count: 36, seed: 42' in html
    assert 'id="randomAttestation"' in html
    assert 'api("/api/random-attestation"' in html
    assert 'id="tamperTimeline"' in html
    assert 'data-tamper-stage="copy"' in html
    assert 'data-tamper-stage="isolate"' in html
    assert 'id="tamperRecomputedHash"' in html
    assert "waitForPlayback(650)" in html
    assert 'maxTicksLimit: 12' in html
    assert html.index('id="trust"') < html.index('id="input"') < html.index('id="records"')


def test_legacy_carbon_credit_records_remain_readable():
    records = [
        {
            "tx_type": "CARBON_FOOTPRINT",
            "block_hash": "legacy-hash",
            "payload": {
                "session_id": "legacy-session",
                "charge_kwh": 10,
                "carbon_kg": 4,
                "carbon_reduction_kg": 1,
                "carbon_credit": 10,
            },
        }
    ]

    summary = service.build_summary(records, {"valid": True, "reason": "ok"})

    assert summary["total_carbon_points"] == 10
    assert summary["total_carbon_credit"] == 10
    assert summary["total_market_carbon_kg"] == 4
    assert summary["credit_policy_versions"] == ["legacy-v1"]
