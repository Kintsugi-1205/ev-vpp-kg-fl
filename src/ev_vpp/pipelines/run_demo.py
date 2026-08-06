"""Run the EV-VPP end-to-end demo pipeline."""

from __future__ import annotations

from ev_vpp.kg import builder
from ev_vpp.kg.training import train_all
from ev_vpp.pipelines import run_governance


def main() -> None:
    builder.main()
    train_all()
    run_governance.main()


if __name__ == "__main__":
    main()
