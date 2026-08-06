import json

from ev_vpp.kg.training import train_all


def main() -> None:
    print(json.dumps(train_all(), ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()

