"""Carbon-footprint attestation service, reports, and artifact helpers."""

from __future__ import annotations

import json
from dataclasses import asdict
from html import escape
from pathlib import Path
from typing import Any

from ev_vpp.carbon.sessions import ChargingSession, create_session_from_input, generate_sample_sessions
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


def init_demo(seed: int = 42, count: int = 12, reset: bool = True) -> dict[str, Any]:
    paths = artifact_paths()
    ledger = BlockchainLedger(str(paths["ledger"]))
    if reset:
        ledger.reset()
    sessions = generate_sample_sessions(seed=seed, count=count)
    write_json(paths["offchain"], [asdict(session) for session in sessions])
    records = [
        ledger.append_transaction("CARBON_FOOTPRINT", session.to_public_payload()).to_dict()
        for session in sessions
    ]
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
) -> dict[str, Any]:
    paths = artifact_paths()
    session = create_session_from_input(
        vehicle_id=vehicle_id,
        station_id=station_id,
        charge_kwh=charge_kwh,
        green_energy_ratio=green_energy_ratio,
        grid_ci_g_per_kwh=grid_ci_g_per_kwh,
        started_at=started_at,
        session_id=session_id,
    )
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
    result = BlockchainLedger(str(paths["ledger"])).create_tampered_copy(paths["tampered"])
    return result.to_dict()


def build_summary(records: list[dict[str, Any]], verification: LedgerVerificationResult | dict[str, Any]) -> dict[str, Any]:
    verification_payload = verification.to_dict() if isinstance(verification, LedgerVerificationResult) else verification
    carbon_records = [record for record in records if record.get("tx_type") == "CARBON_FOOTPRINT"]
    payloads = [record.get("payload", {}) for record in carbon_records]
    return {
        "record_count": len(carbon_records),
        "total_charge_kwh": round(sum(float(item.get("charge_kwh", 0.0)) for item in payloads), 6),
        "total_carbon_kg": round(sum(float(item.get("carbon_kg", 0.0)) for item in payloads), 6),
        "total_carbon_reduction_kg": round(sum(float(item.get("carbon_reduction_kg", 0.0)) for item in payloads), 6),
        "total_carbon_credit": round(sum(float(item.get("carbon_credit", 0.0)) for item in payloads), 6),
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
    if create_tampered_copy and Path(paths["ledger"]).exists():
        summary["tamper_verification"] = ledger.create_tampered_copy(paths["tampered"]).to_dict()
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
    carbon_records = [record for record in records if record.get("tx_type") == "CARBON_FOOTPRINT"]
    rows = "\n".join(_record_row(record) for record in carbon_records)
    chain = summary.get("chain_verification", {})
    tamper = summary.get("tamper_verification", {})
    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>EV Carbon Attestation Report</title>
  <style>
    body {{ margin: 0; font-family: Arial, "Microsoft YaHei", sans-serif; background: #f5f7fb; color: #172033; }}
    main {{ max-width: 1180px; margin: 0 auto; padding: 24px; }}
    .panel, .metric {{ background: #fff; border: 1px solid #d9e1ec; border-radius: 8px; padding: 18px; margin-bottom: 16px; }}
    .metrics {{ display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 12px; }}
    .label {{ color: #667085; font-size: 13px; }}
    .value {{ font-size: 26px; font-weight: 800; margin-top: 6px; }}
    .ok {{ color: #13795b; }}
    .bad {{ color: #b42318; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 14px; }}
    th, td {{ border-bottom: 1px solid #d9e1ec; padding: 9px 8px; text-align: left; }}
    th {{ color: #667085; background: #fbfcff; }}
    code {{ color: #225ea8; word-break: break-all; font-size: 12px; }}
    .table-wrap {{ overflow-x: auto; }}
  </style>
</head>
<body>
  <main>
    <section class="panel">
      <h1>EV Carbon Footprint Blockchain Attestation</h1>
      <p>Charging carbon emissions, reductions, and carbon credits are recorded in an append-only hash-linked ledger.</p>
      <p class="{'ok' if chain.get('valid') else 'bad'}">Ledger: {escape(str(chain.get('reason', '-')))}</p>
      <p class="{'bad' if tamper and not tamper.get('valid') else 'ok'}">Tamper check: {escape(str(tamper.get('reason', '-')))}</p>
    </section>
    <section class="metrics">
      <div class="metric"><div class="label">Records</div><div class="value">{summary['record_count']}</div></div>
      <div class="metric"><div class="label">Charge kWh</div><div class="value">{summary['total_charge_kwh']:.3f}</div></div>
      <div class="metric"><div class="label">Carbon kg</div><div class="value">{summary['total_carbon_kg']:.3f}</div></div>
      <div class="metric"><div class="label">Reduction kg</div><div class="value ok">{summary['total_carbon_reduction_kg']:.3f}</div></div>
      <div class="metric"><div class="label">Credits</div><div class="value ok">{summary['total_carbon_credit']:.3f}</div></div>
    </section>
    <section class="panel">
      <h2>Attestation Records</h2>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Session</th><th>Station</th><th>Vehicle hash</th><th>Charge</th><th>CI</th><th>Green</th><th>Carbon</th><th>Reduction</th><th>Credit</th><th>Block hash</th></tr></thead>
          <tbody>{rows}</tbody>
        </table>
      </div>
    </section>
  </main>
</body>
</html>
"""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(html, encoding="utf-8")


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
        f"<td>{float(payload.get('carbon_credit', 0.0)):.3f}</td>"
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
