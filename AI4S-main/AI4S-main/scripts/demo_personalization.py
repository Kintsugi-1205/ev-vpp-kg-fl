"""个性化演示脚本（P5-3）。

展示同一用户从冷启动经 5 次 carbon 反馈后画像变化 → optimizer 权重变化 → 推荐排名变化。

用法：
    python scripts/demo_personalization.py

可复现：内部使用固定 user_id，每次运行从全新临时 SQLite 开始。
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

# 确保 recsys 可导入
sys.path.insert(0, str(Path(__file__).parent.parent))

from ev_charging.recsys.optimizer import ChargingOptimizer, CandidatePlan
from ev_charging.recsys.profile import BaseProfile
from ev_charging.recsys.profile_manager import UserProfileManager
from ev_charging.recsys.station import SHANGHAI_DEMO_STATIONS, UserLocation, find_nearby
from ev_charging.recsys.storage.sqlite_profile_store import SqliteProfileStore
from ev_charging.recsys.strategy_adjuster import ProfileBasedStrategyAdjuster


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

USER_ID = "demo_user_001"
LOCATION = (31.2304, 121.4737)


def _weights_from_profile(profile: BaseProfile) -> tuple[float, float, float]:
    adjuster = ProfileBasedStrategyAdjuster()
    params = adjuster.adjust_optimizer_params(profile)
    return (
        round(params.get("carbon_weight", 1 / 3), 3),
        round(params.get("cost_weight", 1 / 3), 3),
        round(params.get("time_weight", 1 / 3), 3),
    )


def _top_3(carbon_w: float, cost_w: float, time_w: float) -> list[dict]:
    """用给定权重对附近充电站排名，返回前 3 名。"""
    optimizer = ChargingOptimizer(
        carbon_weight=carbon_w,
        cost_weight=cost_w,
        time_weight=time_w,
    )
    user_loc = UserLocation(*LOCATION)
    nearby = find_nearby(SHANGHAI_DEMO_STATIONS, user_loc, max_radius_km=50)

    hour = 14
    kwh = 30.0
    ci_g_kwh = 550.0  # fixed CI for comparison purity
    plans = [
        CandidatePlan(
            station=swd.station,
            hour=hour,
            kwh=kwh,
            ci_g_kwh=ci_g_kwh,
        )
        for swd in nearby
    ]
    result = optimizer.rank(plans)
    return [
        {
            "name": r.station.name,
            "cost_cny": round(r.cost_cny, 2),
            "carbon_kg": round(r.carbon_kg, 3),
            "score": round(r.score, 4),
        }
        for r in result.ranked[:3]
    ]


def _print_profile_summary(label: str, profile: BaseProfile) -> None:
    sens = profile.dynamic_features
    carbon_w, cost_w, time_w = _weights_from_profile(profile)
    print(f"\n{'─' * 55}")
    print(f"  {label}")
    print(f"  碳敏感度: {sens.get('carbon_sensitivity', 0.5):.3f}  "
          f"成本敏感度: {sens.get('cost_sensitivity', 0.5):.3f}  "
          f"时效敏感度: {sens.get('time_sensitivity', 0.5):.3f}")
    print(f"  Optimizer 权重 → carbon={carbon_w}  cost={cost_w}  time={time_w}")


def _print_ranking(label: str, carbon_w: float, cost_w: float, time_w: float) -> None:
    top = _top_3(carbon_w, cost_w, time_w)
    print(f"\n  排名（{label}）:")
    for i, r in enumerate(top, 1):
        print(f"    {i}. {r['name']:20s} 碳:{r['carbon_kg']:.3f}kg  "
              f"费:{r['cost_cny']:.2f}元  分:{r['score']:.4f}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    print("=" * 55)
    print("  Phase 22 个性化演示：冷启动 → 反馈 → 画像 → 排名")
    print("=" * 55)

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "profiles.db"
        store = SqliteProfileStore(db_path)
        manager = UserProfileManager(store)

        # --- 阶段 1: 冷启动 ---
        profile_before = manager.get_or_create(USER_ID)
        w_before = _weights_from_profile(profile_before)
        _print_profile_summary("阶段 1: 冷启动画像（均匀默认值）", profile_before)
        _print_ranking("冷启动", *w_before)

        # --- 阶段 2: 5 次 carbon 正向反馈 ---
        print(f"\n{'─' * 55}")
        print("  阶段 2: 模拟 5 次「更绿」偏好反馈…")
        for i in range(1, 6):
            profile = manager.apply_feedback(USER_ID, signals={"carbon": 1.0})
            carbon_sens = profile.dynamic_features.get("carbon_sensitivity", 0.5)
            print(f"    反馈 {i}/5 → carbon_sensitivity={carbon_sens:.3f}")

        # --- 阶段 3: 更新后画像 ---
        profile_after = manager.get_or_create(USER_ID)
        w_after = _weights_from_profile(profile_after)
        _print_profile_summary("阶段 3: 5 次反馈后画像", profile_after)
        _print_ranking("反馈后", *w_after)

        # --- 汇总变化 ---
        print(f"\n{'─' * 55}")
        print("  变化汇总")
        print(f"  carbon_weight:  {w_before[0]:.3f} → {w_after[0]:.3f}  "
              f"{'↑ 提升' if w_after[0] > w_before[0] else '↓ 下降'}")
        print(f"  cost_weight:    {w_before[1]:.3f} → {w_after[1]:.3f}")
        print(f"  time_weight:    {w_before[2]:.3f} → {w_after[2]:.3f}")

        changed = w_before != w_after
        if changed:
            print("\n  ✓ 个性化演示成功：画像变化 → 权重变化 → 排名调整")
        else:
            print("\n  ⚠ 画像未变化，请检查反馈链路")

    print("=" * 55)
    return 0 if changed else 1


if __name__ == "__main__":
    sys.exit(main())
