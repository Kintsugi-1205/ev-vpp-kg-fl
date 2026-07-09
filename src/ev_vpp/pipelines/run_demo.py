"""Run the EV-VPP end-to-end demo pipeline."""

from __future__ import annotations

from ev_vpp.pipelines import build_data, run_governance


def main() -> None:
    build_data.main()
    run_governance.main()


if __name__ == "__main__":
    main()
