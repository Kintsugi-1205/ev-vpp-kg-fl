"""Command-line interface for EV carbon-footprint attestation."""

from __future__ import annotations

import argparse
import json

from ev_vpp.governance import carbon_attestation as service


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="EV carbon blockchain attestation CLI")
    subparsers = parser.add_subparsers(dest="command")

    init_parser = subparsers.add_parser("init-demo", help="Generate sample sessions and reset the carbon ledger.")
    init_parser.add_argument("--seed", type=int, default=42)
    init_parser.add_argument("--count", type=int, default=12)
    init_parser.add_argument("--append", action="store_true", help="Append demo data instead of resetting.")

    add_parser = subparsers.add_parser("add", help="Add one charging carbon attestation.")
    add_parser.add_argument("--vehicle", required=True)
    add_parser.add_argument("--station", required=True)
    add_parser.add_argument("--charge-kwh", type=float, required=True)
    add_parser.add_argument("--green-ratio", type=float, required=True)
    add_parser.add_argument("--grid-ci", type=float, required=True)
    add_parser.add_argument("--started-at")
    add_parser.add_argument("--session-id")

    subparsers.add_parser("list", help="List carbon attestation ledger records as JSON.")
    subparsers.add_parser("verify", help="Verify the carbon attestation ledger.")
    subparsers.add_parser("tamper-demo", help="Create and verify a tampered carbon ledger copy.")
    subparsers.add_parser("report", help="Regenerate the carbon attestation HTML report.")

    serve_parser = subparsers.add_parser("serve", help="Start the local web input service.")
    serve_parser.add_argument("--host", default="127.0.0.1")
    serve_parser.add_argument("--port", type=int, default=8000)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    command = args.command or "init-demo"

    if command == "init-demo":
        result = service.init_demo(seed=args.seed, count=args.count, reset=not args.append)
    elif command == "add":
        result = service.add_attestation(
            vehicle_id=args.vehicle,
            station_id=args.station,
            charge_kwh=args.charge_kwh,
            green_energy_ratio=args.green_ratio,
            grid_ci_g_per_kwh=args.grid_ci,
            started_at=args.started_at,
            session_id=args.session_id,
        )
    elif command == "list":
        result = service.records_payload()
    elif command == "verify":
        result = service.verify_payload()
    elif command == "tamper-demo":
        result = service.tamper_demo()
    elif command == "report":
        result = service.export_report()
    elif command == "serve":
        from ev_vpp.governance.carbon_attestation_web import run_server

        run_server(host=args.host, port=args.port)
        return
    else:
        raise ValueError(f"unknown command: {command}")

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
