"""Single lightweight project runner.

Run from the project root:
    python run.py build-data
    python run.py train-federated --aggregation positive --use-pos-weight
    python run.py carbon init-demo
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"


COMMANDS = {
    "build-data": ("ev_vpp.pipelines.build_data", "Build episode samples and KG data."),
    "train-tabular": ("ev_vpp.learning.train_tabular", "Train the tabular baseline."),
    "train-centralized": ("ev_vpp.learning.train_centralized", "Train the centralized KG model."),
    "train-federated": ("ev_vpp.learning.train_federated", "Train the federated KG model."),
    "train-models": ("ev_vpp.pipelines.train_models", "Run tabular, centralized KG, and federated KG training."),
    "governance": ("ev_vpp.pipelines.run_governance", "Run the governance settlement pipeline."),
    "demo": ("ev_vpp.pipelines.run_demo", "Run data build and governance demo."),
    "carbon": ("ev_vpp.pipelines.carbon_attestation", "Run carbon attestation CLI commands."),
}


def main() -> None:
    if len(sys.argv) < 2 or sys.argv[1] in {"-h", "--help", "help"}:
        print_help()
        return

    command = sys.argv[1]
    args = sys.argv[2:]
    if command == "test":
        raise SystemExit(subprocess.call([sys.executable, "-m", "pytest", "-q", *args], cwd=ROOT))

    if command not in COMMANDS:
        print(f"Unknown command: {command}\n", file=sys.stderr)
        print_help()
        raise SystemExit(2)

    sys.path.insert(0, str(SRC))
    module_name, _ = COMMANDS[command]
    sys.argv = [f"run.py {command}", *args]
    module = __import__(module_name, fromlist=["main"])
    module.main()


def print_help() -> None:
    print("Usage: python run.py <command> [args...]")
    print()
    print("Commands:")
    for name, (_, description) in COMMANDS.items():
        print(f"  {name:<18} {description}")
    print("  test               Run pytest.")
    print()
    print("Examples:")
    print("  python run.py build-data")
    print("  python run.py train-federated --aggregation positive --use-pos-weight")
    print("  python run.py governance")
    print("  python run.py carbon init-demo")
    print("  python run.py carbon serve --port 8000")


if __name__ == "__main__":
    main()
