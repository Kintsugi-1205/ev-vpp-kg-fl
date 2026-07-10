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
    init_parser.add_argument("--count", type=int, default=36)
    init_parser.add_argument("--append", action="store_true", help="Append demo data instead of resetting.")

    subparsers.add_parser(
        "train-generator",
        help="Train and persist the synthetic charging-session Copula model.",
    )

    add_parser = subparsers.add_parser("add", help="Add one charging carbon attestation.")
    add_parser.add_argument("--vehicle", required=True)
    add_parser.add_argument("--station", required=True)
    add_parser.add_argument("--charge-kwh", type=float, required=True)
    add_parser.add_argument("--green-ratio", type=float, required=True)
    add_parser.add_argument("--grid-ci", type=float, required=True)
    add_parser.add_argument("--started-at")
    add_parser.add_argument("--session-id")
    add_parser.add_argument("--region", default="national")
    add_parser.add_argument("--metering-source", default="self_reported", choices=["verified", "platform", "self_reported"])
    add_parser.add_argument("--factor-source", default="manual", choices=["official_time_region", "official_annual_region", "modeled", "manual"])
    add_parser.add_argument("--certified-green-ratio", type=float, default=0.0)
    add_parser.add_argument("--green-certificate-id")
    add_parser.add_argument("--green-certificate-retired", action="store_true")
    add_parser.add_argument("--green-certificate-time-matched", action="store_true")
    add_parser.add_argument("--residual-mix-ci", type=float)
    add_parser.add_argument("--dispatch-ref")
    add_parser.add_argument("--counterfactual-ci", type=float)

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
    elif command == "train-generator":
        result = service.train_generator()
    elif command == "add":
        result = service.add_attestation(
            vehicle_id=args.vehicle,
            station_id=args.station,
            charge_kwh=args.charge_kwh,
            green_energy_ratio=args.green_ratio,
            grid_ci_g_per_kwh=args.grid_ci,
            started_at=args.started_at,
            session_id=args.session_id,
            region=args.region,
            metering_source=args.metering_source,
            factor_source=args.factor_source,
            certified_green_ratio=args.certified_green_ratio,
            green_certificate_id=args.green_certificate_id,
            green_certificate_retired=args.green_certificate_retired,
            green_certificate_time_matched=args.green_certificate_time_matched,
            residual_mix_ci_g_per_kwh=args.residual_mix_ci,
            dispatch_reference=args.dispatch_ref,
            counterfactual_ci_g_per_kwh=args.counterfactual_ci,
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
