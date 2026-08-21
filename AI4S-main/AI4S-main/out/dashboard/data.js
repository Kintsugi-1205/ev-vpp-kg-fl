window.DASHBOARD_DATA = {
  "user": "demo_user",
  "points_balance": 291,
  "carbon_timeline": [
    {
      "ref": "CREDIT-d1",
      "reduction_kg": 18.2,
      "grade": "A"
    },
    {
      "ref": "CREDIT-d2",
      "reduction_kg": 9.6,
      "grade": "B"
    },
    {
      "ref": "CREDIT-d3",
      "reduction_kg": 22.7,
      "grade": "A"
    },
    {
      "ref": "CREDIT-d4",
      "reduction_kg": 4.1,
      "grade": "C"
    },
    {
      "ref": "CREDIT-d5",
      "reduction_kg": 15.3,
      "grade": "A"
    }
  ],
  "reduction_total_kg": 69.9,
  "grade_distribution": {
    "A": 3,
    "B": 1,
    "C": 1
  },
  "redemptions": [
    {
      "txn_id": "PTS-8c75f6223888e11cff472c00",
      "user_hash": "d946ad77f5db326a",
      "delta": -200,
      "kind": "redeem",
      "source": "charge_5kwh",
      "ref": "rd-1",
      "issued_at": "2026-06-15T05:49:06.611367+00:00"
    },
    {
      "txn_id": "PTS-5898952e4137338a5e3d8f87",
      "user_hash": "d946ad77f5db326a",
      "delta": -150,
      "kind": "redeem",
      "source": "parking_2h",
      "ref": "rd-2",
      "issued_at": "2026-06-15T05:49:06.613087+00:00"
    }
  ],
  "incentive_loop": [
    {
      "node": "reduce",
      "label": "绿色充电减排",
      "source": "carbon_accounting"
    },
    {
      "node": "earn",
      "label": "碳积分发放",
      "source": "credit_contract"
    },
    {
      "node": "redeem",
      "label": "跨场景兑换",
      "source": "redemption_catalog"
    },
    {
      "node": "reengage",
      "label": "再激励充电",
      "source": "proactive_engine"
    }
  ]
};
