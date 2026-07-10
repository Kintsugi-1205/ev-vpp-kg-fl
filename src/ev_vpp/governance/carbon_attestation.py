"""Carbon-footprint attestation service, reports, and artifact helpers."""

from __future__ import annotations

import json
import secrets
from dataclasses import asdict
from html import escape
from pathlib import Path
from typing import Any

from ev_vpp.carbon.sessions import (
    ChargingSession,
    create_session_from_input,
    generate_random_session,
    generate_sample_sessions,
)
from ev_vpp.carbon.session_generator import (
    DEFAULT_EPISODE_PATH,
    DEFAULT_MODEL_PATH,
    train_session_generator,
)
from ev_vpp.governance import carbon_attestation_ui as ui
from ev_vpp.governance.ledger import BlockchainLedger, LedgerVerificationResult
from ev_vpp.paths import LEDGER_DIR, REPORT_DIR, ensure_runtime_dirs


def artifact_paths() -> dict[str, Path]:
    ensure_runtime_dirs()
    return {
        "offchain": REPORT_DIR / "sample_charging_data.json",
        "ledger": LEDGER_DIR / "carbon_attestation_ledger.jsonl",
        "tampered": LEDGER_DIR / "tampered_carbon_attestation_ledger.jsonl",
        "summary": REPORT_DIR / "carbon_attestation_summary.json",
        "html": REPORT_DIR / "carbon_attestation_report.html",
    }


def write_json(path: str | Path, payload: Any) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(_json_safe(payload), ensure_ascii=False, indent=2), encoding="utf-8")


def read_json(path: str | Path, default: Any) -> Any:
    file_path = Path(path)
    if not file_path.exists():
        return default
    return json.loads(file_path.read_text(encoding="utf-8"))


def train_generator(
    episode_path: str | Path = DEFAULT_EPISODE_PATH,
    model_path: str | Path = DEFAULT_MODEL_PATH,
) -> dict[str, Any]:
    model = train_session_generator(episode_path=episode_path, model_path=model_path)
    return {
        "model_path": str(model_path),
        "model_version": model["model_version"],
        "training_count": model["training_count"],
        "source_sha256": model["source_sha256"],
        "scenario_probabilities": {
            name: scenario["probability"] for name, scenario in model["scenarios"].items()
        },
    }


def init_demo(seed: int = 42, count: int = 36, reset: bool = True) -> dict[str, Any]:
    paths = artifact_paths()
    ledger = BlockchainLedger(str(paths["ledger"]))
    if reset:
        ledger.reset()
    sessions = generate_sample_sessions(seed=seed, count=count)
    existing_records = ledger.records()
    accepted_sessions = []
    records = []
    for session in sessions:
        try:
            _validate_unique_attestation(existing_records, session)
        except ValueError:
            continue
        record = ledger.append_transaction("CARBON_FOOTPRINT", session.to_public_payload()).to_dict()
        accepted_sessions.append(session)
        records.append(record)
        existing_records.append(record)
    if reset:
        write_json(paths["offchain"], [asdict(session) for session in accepted_sessions])
    else:
        offchain = read_json(paths["offchain"], [])
        offchain.extend(asdict(session) for session in accepted_sessions)
        write_json(paths["offchain"], offchain)
    report = export_report(create_tampered_copy=True)
    return {
        "records_created": len(records),
        "ledger_path": str(paths["ledger"]),
        "html_path": report["html_path"],
        "verification": report["summary"]["chain_verification"],
    }


def add_attestation(
    *,
    vehicle_id: str,
    station_id: str,
    charge_kwh: float,
    green_energy_ratio: float,
    grid_ci_g_per_kwh: float,
    started_at: str | None = None,
    session_id: str | None = None,
    region: str = "national",
    metering_source: str = "self_reported",
    factor_source: str = "manual",
    certified_green_ratio: float = 0.0,
    green_certificate_id: str | None = None,
    green_certificate_retired: bool = False,
    green_certificate_time_matched: bool = False,
    residual_mix_ci_g_per_kwh: float | None = None,
    dispatch_reference: str | None = None,
    counterfactual_ci_g_per_kwh: float | None = None,
) -> dict[str, Any]:
    session = create_session_from_input(
        vehicle_id=vehicle_id,
        station_id=station_id,
        charge_kwh=charge_kwh,
        green_energy_ratio=green_energy_ratio,
        grid_ci_g_per_kwh=grid_ci_g_per_kwh,
        started_at=started_at,
        session_id=session_id,
        region=region,
        metering_source=metering_source,
        factor_source=factor_source,
        certified_green_ratio=certified_green_ratio,
        green_certificate_id=green_certificate_id,
        green_certificate_retired=green_certificate_retired,
        green_certificate_time_matched=green_certificate_time_matched,
        residual_mix_ci_g_per_kwh=residual_mix_ci_g_per_kwh,
        dispatch_reference=dispatch_reference,
        counterfactual_ci_g_per_kwh=counterfactual_ci_g_per_kwh,
    )
    return _persist_attestation(session)


def add_random_attestation(*, seed: int | None = None) -> dict[str, Any]:
    """Generate one model-backed charging session and immediately attest it."""

    actual_seed = int(seed if seed is not None else secrets.randbits(63))
    session = generate_random_session(seed=actual_seed)
    result = _persist_attestation(session)
    result["generation"] = {"seed": actual_seed, "source": "charging_session_generator"}
    return result


def _persist_attestation(session: ChargingSession) -> dict[str, Any]:
    """Persist an already constructed session without transforming its subject hash."""

    paths = artifact_paths()
    existing_records = records_payload()
    _validate_unique_attestation(existing_records, session)
    offchain = read_json(paths["offchain"], [])
    offchain.append(asdict(session))
    write_json(paths["offchain"], offchain)
    ledger = BlockchainLedger(str(paths["ledger"]))
    record = ledger.append_transaction("CARBON_FOOTPRINT", session.to_public_payload()).to_dict()
    report = export_report(create_tampered_copy=False)
    return {
        "session": asdict(session),
        "attestation": record,
        "verification": report["summary"]["chain_verification"],
    }


def records_payload() -> list[dict[str, Any]]:
    return BlockchainLedger(str(artifact_paths()["ledger"])).records()


def verify_payload() -> dict[str, Any]:
    return BlockchainLedger(str(artifact_paths()["ledger"])).verify_chain_result().to_dict()


def tamper_demo() -> dict[str, Any]:
    paths = artifact_paths()
    return BlockchainLedger(str(paths["ledger"])).create_tampered_copy_trace(paths["tampered"])


def build_summary(records: list[dict[str, Any]], verification: LedgerVerificationResult | dict[str, Any]) -> dict[str, Any]:
    verification_payload = verification.to_dict() if isinstance(verification, LedgerVerificationResult) else verification
    carbon_records = [record for record in records if record.get("tx_type") == "CARBON_FOOTPRINT"]
    payloads = [record.get("payload", {}) for record in carbon_records]
    total_energy = sum(float(item.get("charge_kwh", 0.0)) for item in payloads)
    market_rows = [
        item.get("market_carbon_kg", item.get("carbon_kg"))
        for item in payloads
        if item.get("market_carbon_kg", item.get("carbon_kg")) is not None
    ]
    total_points = sum(float(item.get("carbon_points", item.get("carbon_credit", 0.0))) for item in payloads)
    verified_green_kwh = sum(float(item.get("verified_green_kwh", 0.0)) for item in payloads)
    weighted_quality = (
        sum(
            float(item.get("data_quality_factor", 1.0)) * float(item.get("charge_kwh", 0.0))
            for item in payloads
        )
        / total_energy
        if total_energy > 0
        else 0.0
    )
    policy_versions = sorted({str(item.get("credit_policy_version", "legacy-v1")) for item in payloads})
    return {
        "record_count": len(carbon_records),
        "total_charge_kwh": round(total_energy, 6),
        "total_carbon_kg": round(sum(float(item.get("carbon_kg", 0.0)) for item in payloads), 6),
        "total_location_carbon_kg": round(
            sum(float(item.get("location_carbon_kg", item.get("carbon_kg", 0.0))) for item in payloads),
            6,
        ),
        "total_market_carbon_kg": round(sum(float(value) for value in market_rows), 6) if market_rows else None,
        "total_baseline_carbon_kg": round(sum(float(item.get("baseline_carbon_kg", 0.0)) for item in payloads), 6),
        "total_carbon_reduction_kg": round(sum(float(item.get("carbon_reduction_kg", 0.0)) for item in payloads), 6),
        "total_carbon_points": round(total_points, 6),
        "total_carbon_credit": round(total_points, 6),
        "verified_green_ratio": round(verified_green_kwh / total_energy, 6) if total_energy > 0 else 0.0,
        "avg_data_quality_factor": round(weighted_quality, 6),
        "credit_policy_versions": policy_versions,
        "first_attestation_id": carbon_records[0]["block_hash"] if carbon_records else None,
        "last_block_hash": records[-1]["block_hash"] if records else None,
        "chain_verification": verification_payload,
    }


def export_report(create_tampered_copy: bool = True) -> dict[str, Any]:
    paths = artifact_paths()
    ledger = BlockchainLedger(str(paths["ledger"]))
    records = ledger.records()
    verification = ledger.verify_chain_result()
    summary = build_summary(records, verification)
    if create_tampered_copy and any(
        record.get("tx_type") == "CARBON_FOOTPRINT" for record in records
    ):
        summary["tamper_verification"] = ledger.create_tampered_copy_trace(paths["tampered"])
    write_json(paths["summary"], summary)
    write_html_report(paths["html"], summary, records)
    return {
        "summary": summary,
        "html_path": str(paths["html"]),
        "summary_path": str(paths["summary"]),
        "ledger_path": str(paths["ledger"]),
        "tampered_path": str(paths["tampered"]),
    }


def write_html_report(path: str | Path, summary: dict[str, Any], records: list[dict[str, Any]]) -> None:
    tamper = summary.get("tamper_verification", {})
    report_path = Path(path)
    ui.copy_chart_asset(report_path.parent / "assets")
    html = ui.build_page(
        title="EV-VPP 碳足迹区块链存证报告",
        subtitle="展示双轨排放、减排、碳效积分和哈希链完整性，支持离线打开与筛选查看。",
        records=records,
        summary=summary,
        tamper=tamper,
        mode="report",
        chart_src=f"assets/{ui.CHART_ASSET_NAME}",
    )
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(html, encoding="utf-8")


def _validate_unique_attestation(records: list[dict[str, Any]], session: ChargingSession) -> None:
    for record in records:
        if record.get("tx_type") != "CARBON_FOOTPRINT":
            continue
        payload = record.get("payload", {})
        policy_version = payload.get("credit_policy_version", "legacy-v1")
        if (
            payload.get("station_id") == session.station_id
            and payload.get("session_id") == session.session_id
            and policy_version == session.credit_policy_version
        ):
            raise ValueError(
                f"duplicate carbon attestation: {session.station_id}/{session.session_id}/{session.credit_policy_version}"
            )
        if (
            session.green_claim_eligible
            and session.green_certificate_id
            and payload.get("green_certificate_id") == session.green_certificate_id
            and payload.get("green_claim_eligible") is True
        ):
            raise ValueError(f"green certificate already used: {session.green_certificate_id}")


def _record_row(record: dict[str, Any]) -> str:
    payload = record.get("payload", {})
    return (
        "<tr>"
        f"<td>{escape(str(payload.get('session_id', '-')))}</td>"
        f"<td>{escape(str(payload.get('station_id', '-')))}</td>"
        f"<td><code>{_short(str(payload.get('vehicle_hash', '-')), 8)}</code></td>"
        f"<td>{float(payload.get('charge_kwh', 0.0)):.3f}</td>"
        f"<td>{float(payload.get('grid_ci_g_per_kwh', 0.0)):.1f}</td>"
        f"<td>{float(payload.get('green_energy_ratio', 0.0)) * 100:.1f}%</td>"
        f"<td>{float(payload.get('carbon_kg', 0.0)):.3f}</td>"
        f"<td>{float(payload.get('carbon_reduction_kg', 0.0)):.3f}</td>"
        f"<td>{float(payload.get('carbon_points', payload.get('carbon_credit', 0.0))):.3f}</td>"
        f"<td><code>{_short(str(record.get('block_hash', '-')))}</code></td>"
        "</tr>"
    )


def _short(value: str, size: int = 10) -> str:
    if len(value) <= size * 2 + 3:
        return escape(value)
    return escape(f"{value[:size]}...{value[-size:]}")


def _json_safe(payload):
    if hasattr(payload, "to_dict"):
        return payload.to_dict()
    if isinstance(payload, dict):
        return {key: _json_safe(value) for key, value in payload.items()}
    if isinstance(payload, list):
        return [_json_safe(item) for item in payload]
    return payload
