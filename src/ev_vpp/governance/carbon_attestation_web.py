"""Small standard-library web API for real-time carbon attestation input."""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from ev_vpp.governance import carbon_attestation as service


INDEX_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>EV Carbon Attestation Input</title>
  <style>
    body { margin: 0; font-family: Arial, "Microsoft YaHei", sans-serif; background: #f5f7fb; color: #172033; }
    main { max-width: 1180px; margin: 0 auto; padding: 24px; }
    .panel { background: #fff; border: 1px solid #d9e1ec; border-radius: 8px; padding: 18px; margin-bottom: 16px; }
    .grid { display: grid; grid-template-columns: 360px minmax(0, 1fr); gap: 16px; align-items: start; }
    label { display: block; color: #667085; font-size: 13px; margin: 12px 0 6px; }
    input { width: 100%; padding: 10px; border: 1px solid #d9e1ec; border-radius: 6px; font: inherit; }
    button { border: 0; border-radius: 6px; padding: 10px 12px; background: #225ea8; color: #fff; font-weight: 700; cursor: pointer; margin-top: 12px; }
    button.secondary { background: #465668; }
    button.warn { background: #b42318; }
    .actions { display: flex; gap: 8px; flex-wrap: wrap; }
    .status { padding: 12px; border-radius: 8px; background: #edf5ff; color: #225ea8; margin-top: 12px; white-space: pre-wrap; }
    .ok { color: #13795b; }
    .bad { color: #b42318; }
    table { width: 100%; border-collapse: collapse; font-size: 14px; min-width: 900px; }
    th, td { border-bottom: 1px solid #d9e1ec; padding: 9px 8px; text-align: left; vertical-align: top; }
    th { color: #667085; background: #fbfcff; white-space: nowrap; }
    code { color: #225ea8; word-break: break-all; font-size: 12px; }
    .table-wrap { overflow-x: auto; border: 1px solid #d9e1ec; border-radius: 8px; }
    .cards { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; margin-bottom: 12px; }
    .card { border: 1px solid #d9e1ec; border-radius: 8px; padding: 12px; background: #fbfcff; }
    .label { color: #667085; font-size: 13px; margin-bottom: 6px; }
    .value { font-size: 22px; font-weight: 800; }
    @media (max-width: 860px) { .grid, .cards { grid-template-columns: 1fr; } }
  </style>
</head>
<body>
  <main>
    <section class="panel">
      <h1>EV Carbon Footprint Blockchain Attestation</h1>
      <p>Input charging data, submit an attestation, and verify the hash-linked ledger in real time.</p>
    </section>
    <div class="grid">
      <section class="panel">
        <h2>Submit charging data</h2>
        <form id="attestForm">
          <label>Vehicle ID</label><input name="vehicle_id" value="EV001" required>
          <label>Station ID</label><input name="station_id" value="ST-1" required>
          <label>Charge amount (kWh)</label><input name="charge_kwh" type="number" min="0.001" step="0.001" value="18.5" required>
          <label>Green energy ratio (0-1)</label><input name="green_energy_ratio" type="number" min="0" max="1" step="0.01" value="0.72" required>
          <label>Grid carbon intensity (g/kWh)</label><input name="grid_ci_g_per_kwh" type="number" min="0" step="0.1" value="315" required>
          <label>Session ID (optional)</label><input name="session_id" placeholder="auto generated">
          <div class="actions">
            <button type="submit">Submit attestation</button>
            <button type="button" class="secondary" id="initDemo">Reset demo data</button>
            <button type="button" class="warn" id="tamperDemo">Run tamper test</button>
          </div>
        </form>
        <div id="status" class="status">Ready.</div>
      </section>
      <section class="panel">
        <h2>Ledger summary</h2>
        <div class="cards">
          <div class="card"><div class="label">Records</div><div class="value" id="recordCount">0</div></div>
          <div class="card"><div class="label">Charge kWh</div><div class="value" id="chargeTotal">0</div></div>
          <div class="card"><div class="label">Carbon kg</div><div class="value" id="carbonTotal">0</div></div>
          <div class="card"><div class="label">Credits</div><div class="value ok" id="creditTotal">0</div></div>
        </div>
        <div id="verifyStatus" class="status">Verification pending.</div>
      </section>
    </div>
    <section class="panel">
      <h2>Attestation records</h2>
      <div class="table-wrap">
        <table><thead><tr><th>Session</th><th>Station</th><th>Charge</th><th>Carbon</th><th>Credit</th><th>Block hash</th></tr></thead><tbody id="recordsBody"></tbody></table>
      </div>
    </section>
  </main>
  <script>
    const statusBox = document.querySelector("#status");
    const verifyBox = document.querySelector("#verifyStatus");
    const form = document.querySelector("#attestForm");
    function shortHash(value, n = 10) { if (!value) return "-"; return value.length > n * 2 ? `${value.slice(0, n)}...${value.slice(-n)}` : value; }
    async function api(path, options = {}) {
      const response = await fetch(path, { headers: { "Content-Type": "application/json" }, ...options });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || response.statusText);
      return data;
    }
    async function refresh() {
      const [records, summary, verification] = await Promise.all([api("/api/records"), api("/api/summary"), api("/api/verify")]);
      document.querySelector("#recordCount").textContent = summary.record_count || 0;
      document.querySelector("#chargeTotal").textContent = Number(summary.total_charge_kwh || 0).toFixed(3);
      document.querySelector("#carbonTotal").textContent = Number(summary.total_carbon_kg || 0).toFixed(3);
      document.querySelector("#creditTotal").textContent = Number(summary.total_carbon_credit || 0).toFixed(3);
      verifyBox.textContent = verification.valid ? `Ledger valid: ${verification.reason}` : `Ledger invalid: ${verification.reason}`;
      verifyBox.className = verification.valid ? "status ok" : "status bad";
      document.querySelector("#recordsBody").innerHTML = records.filter(r => r.tx_type === "CARBON_FOOTPRINT").map(record => {
        const p = record.payload || {};
        return `<tr><td>${p.session_id || "-"}</td><td>${p.station_id || "-"}</td><td>${Number(p.charge_kwh || 0).toFixed(3)}</td><td>${Number(p.carbon_kg || 0).toFixed(3)}</td><td>${Number(p.carbon_credit || 0).toFixed(3)}</td><td><code>${shortHash(record.block_hash)}</code></td></tr>`;
      }).join("");
    }
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const data = Object.fromEntries(new FormData(form).entries());
      try {
        const result = await api("/api/attest", { method: "POST", body: JSON.stringify(data) });
        statusBox.textContent = `Submitted block: ${result.attestation.block_hash}`;
        await refresh();
      } catch (error) { statusBox.textContent = `Error: ${error.message}`; }
    });
    document.querySelector("#initDemo").addEventListener("click", async () => {
      await api("/api/init-demo", { method: "POST", body: JSON.stringify({ reset: true, count: 12, seed: 42 }) });
      statusBox.textContent = "Demo data reset.";
      await refresh();
    });
    document.querySelector("#tamperDemo").addEventListener("click", async () => {
      const result = await api("/api/tamper-demo", { method: "POST", body: "{}" });
      statusBox.textContent = `Tamper copy verification: ${result.reason}`;
    });
    refresh().catch(error => { statusBox.textContent = `Error: ${error.message}`; });
  </script>
</body>
</html>
"""


class AttestationHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path in {"/", "/index.html"}:
            self._send_bytes(INDEX_HTML.encode("utf-8"), "text/html; charset=utf-8")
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
                )
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=400)
                return
            self._send_json(result, status=201)
            return
        if parsed.path == "/api/init-demo":
            payload = self._read_json(default={})
            self._send_json(service.init_demo(seed=int(payload.get("seed", 42)), count=int(payload.get("count", 12)), reset=bool(payload.get("reset", True))))
            return
        if parsed.path == "/api/tamper-demo":
            self._send_json(service.tamper_demo())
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


def run_server(host: str = "127.0.0.1", port: int = 8000) -> None:
    server = ThreadingHTTPServer((host, port), AttestationHandler)
    print(f"EV carbon attestation web app: http://{host}:{port}")
    server.serve_forever()
