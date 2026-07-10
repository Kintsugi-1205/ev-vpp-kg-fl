"""Build episode and KG datasets."""

from __future__ import annotations

from ev_vpp.carbon.session_generator import train_session_generator
from ev_vpp.data_pipeline import episodes, kg_builder
from ev_vpp.paths import ensure_runtime_dirs


def main() -> None:
    ensure_runtime_dirs()
    episodes.main()
    model = train_session_generator()
    print(
        "Wrote outputs/models/charging_session_generator.json "
        f"({model['training_count']} training sessions)"
    )
    kg_builder.main()


if __name__ == "__main__":
    main()
