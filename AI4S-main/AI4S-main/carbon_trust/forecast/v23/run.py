#!/usr/bin/env python3
"""v23 Multi-Output CI Forecaster — unified entry point.

Usage:
    python -m forecast.v23.run forecast       # 7-day multi-output forecast
    python -m forecast.v23.run walkforward     # 7-window walk-forward validation
    python -m forecast.v23.run compare_neso   # v23 vs NESO direct comparison
    python -m forecast.v23.run simulate_7day   # Single 7-day deployment simulation
    python -m forecast.v23.run recursive_demo  # Recursive prediction failure demo
"""

import sys


def main():
    commands = {
        "forecast": "carbon_trust.forecast.v23.forecast",
        "walkforward": "carbon_trust.forecast.v23.walkforward",
        "compare_neso": "carbon_trust.forecast.v23.compare_neso",
        "simulate_7day": "carbon_trust.forecast.v23.simulate_7day",
        "recursive_demo": "carbon_trust.forecast.v23.recursive_demo",
    }

    if len(sys.argv) < 2 or sys.argv[1] not in commands:
        print(__doc__.strip())
        print(f"\nAvailable commands: {', '.join(commands)}")
        sys.exit(1)

    module_name = commands[sys.argv[1]]
    import importlib
    mod = importlib.import_module(module_name)
    if hasattr(mod, "main"):
        mod.main()
    else:
        print(f"Module {module_name} has no main() function")


if __name__ == "__main__":
    main()
