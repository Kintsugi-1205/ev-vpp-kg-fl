"""nanobot skill wrapper: 碳积分查询与兑换"""
import argparse
import json
import logging
import sys
import os

logger = logging.getLogger(__name__)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_DEFAULT_LEDGER_PATH = "carbon_trust/trust/credit_registry/points_ledger.jsonl"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--action", required=True, choices=["balance", "catalog", "redeem", "history"])
    p.add_argument("--user", default="anonymous")
    p.add_argument("--item", default=None)
    args = p.parse_args()

    from carbon_trust.credit.points.points_ledger import PointsLedger
    from carbon_trust.credit.points.points_service import PointsService
    from carbon_trust.credit.contract.credit_contract import CreditContract

    ledger = PointsLedger(ledger_path=_DEFAULT_LEDGER_PATH)
    contract = CreditContract(ledger=ledger)
    svc = PointsService(contract=contract)

    if args.action == "balance":
        result = svc.get_balance(args.user)
        print(json.dumps(result, ensure_ascii=False, indent=2))

    elif args.action == "catalog":
        result = svc.get_catalog()
        print(json.dumps(result, ensure_ascii=False, indent=2))

    elif args.action == "redeem":
        if not args.item:
            print(json.dumps({"error": "需要 --item 参数，如 CHG-001"}, ensure_ascii=False))
            sys.exit(1)
        result = svc.redeem(args.user, args.item, ref=f"nanobot-redeem-{args.item}")
        print(json.dumps(result, ensure_ascii=False, indent=2))

    elif args.action == "history":
        # Use same ledger_path as above (H12 fix: was calling PointsLedger() without path)
        history = ledger.history(args.user)
        print(json.dumps(
            {"user": args.user, "count": len(history), "records": history[-10:]},
            ensure_ascii=False, indent=2,
        ))


if __name__ == "__main__":
    main()
