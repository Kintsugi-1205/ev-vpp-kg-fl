"""Build episode and KG datasets."""

from __future__ import annotations

from ev_vpp.data_pipeline import episodes, kg_builder
from ev_vpp.paths import ensure_runtime_dirs


def main() -> None:
    ensure_runtime_dirs()
    episodes.main()
    kg_builder.main()


if __name__ == "__main__":
    main()
