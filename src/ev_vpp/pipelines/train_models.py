"""Train centralized and federated KG models."""

from __future__ import annotations

from ev_vpp.learning import train_centralized, train_federated, train_tabular


def main() -> None:
    train_tabular.main()
    train_centralized.main()
    train_federated.main()


if __name__ == "__main__":
    main()
