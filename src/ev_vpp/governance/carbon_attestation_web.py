"""Small standard-library web API for real-time carbon attestation input."""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from ev_vpp.governance import carbon_attestation as service
from ev_vpp.governance import carbon_attestation_ui as ui


INDEX_HTML = ui.build_page(
    title="EV-VPP 碳足迹区块链存证",
    subtitle="录入充电数据，实时查看双轨排放、减排、碳效积分与链式账本完整性。",
    records=[],
    summary={},
    mode="live",
    chart_src=f"/assets/{ui.CHART_ASSET_NAME}",
)


class AttestationHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path in {"/", "/index.html"}:
            self._send_bytes(INDEX_HTML.encode("utf-8"), "text/html; charset=utf-8")
            return
        if parsed.path == f"/assets/{ui.CHART_ASSET_NAME}":
            self._send_bytes(ui.chart_asset_path().read_bytes(), "application/javascript; charset=utf-8")
            return
        if parsed.path == "/api/records":
            self._send_json(service.records_payload())
            return
        if parsed.path == "/api/verify":
            self._send_json(service.verify_payload())
            return
        if parsed.path == "/api/summary":
            self._send_json(service.build_summary(service.records_payload(), service.verify_payload()))
            return
        if parsed.path == "/api/report":
            self._send_json(service.export_report())
            return
        self.send_error(404, "Not found")

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/attest":
            payload = self._read_json()
            try:
                result = service.add_attestation(
                    vehicle_id=str(payload["vehicle_id"]),
                    station_id=str(payload["station_id"]),
                    charge_kwh=float(payload["charge_kwh"]),
                    green_energy_ratio=float(payload["green_energy_ratio"]),
                    grid_ci_g_per_kwh=float(payload["grid_ci_g_per_kwh"]),
                    started_at=payload.get("started_at") or None,
                    session_id=payload.get("session_id") or None,
                    region=str(payload.get("region") or "national"),
                    metering_source=str(payload.get("metering_source") or "self_reported"),
                    factor_source=str(payload.get("factor_source") or "manual"),
                    certified_green_ratio=float(payload.get("certified_green_ratio") or 0.0),
                    green_certificate_id=payload.get("green_certificate_id") or None,
                    green_certificate_retired=_as_bool(payload.get("green_certificate_retired")),
                    green_certificate_time_matched=_as_bool(payload.get("green_certificate_time_matched")),
                    residual_mix_ci_g_per_kwh=_optional_float(payload.get("residual_mix_ci_g_per_kwh")),
                    dispatch_reference=payload.get("dispatch_reference") or None,
                    counterfactual_ci_g_per_kwh=_optional_float(payload.get("counterfactual_ci_g_per_kwh")),
                )
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=400)
                return
            self._send_json(result, status=201)
            return
        if parsed.path == "/api/init-demo":
            payload = self._read_json(default={})
            self._send_json(service.init_demo(seed=int(payload.get("seed", 42)), count=int(payload.get("count", 36)), reset=bool(payload.get("reset", True))))
            return
        if parsed.path == "/api/random-attestation":
            try:
                self._send_json(service.add_random_attestation(), status=201)
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=400)
            return
        if parsed.path == "/api/tamper-demo":
            try:
                self._send_json(service.tamper_demo())
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=400)
            return
        self.send_error(404, "Not found")

    def _read_json(self, default=None):
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return default if default is not None else {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def _send_bytes(self, data: bytes, content_type: str, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_json(self, payload, status: int = 200) -> None:
        self._send_bytes(json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"), "application/json; charset=utf-8", status)

    def log_message(self, format: str, *args) -> None:
        print(f"{self.address_string()} - {format % args}")


def _as_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def _optional_float(value) -> float | None:
    if value is None or value == "":
        return None
    return float(value)


def run_server(host: str = "127.0.0.1", port: int = 8000) -> None:
    server = ThreadingHTTPServer((host, port), AttestationHandler)
    print(f"EV carbon attestation web app: http://{host}:{port}")
    server.serve_forever()
