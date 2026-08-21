"""UserProfileManager（EMA 学习引擎）测试 —— P1-3 严格 TDD（先 RED）。

覆盖 DoD：
1. EMA 精确：0.5 + obs 1.0 @α=0.1 → 0.55
2. apply_feedback：正/负信号 ±0.05，越界裁剪 [0,1]
3. 更新后 preference_weights 归一（和≈1）
4. interaction_count 递增 + data_confidence 上升
5. segmenter 提供时 metadata["segment"] 被重算（stub 断言被调用）
6. get_or_create 新用户 is_cold_start=True、data_confidence=0.3
7. 并发 incremental_update 同一 user 不丢更新（8 线程，atomic_update 保证）

只依赖 recsys.* 与标准库（self-contained，绝不 import credit/ 或 trust/）。
"""

from __future__ import annotations

import threading
from typing import Callable

import pytest

from ev_charging.recsys.profile import BaseProfile
from ev_charging.recsys.profile_manager import UserProfileManager
from ev_charging.recsys.storage import SqliteProfileStore


# -- fixtures ------------------------------------------------------------


@pytest.fixture
def store(tmp_db_path) -> SqliteProfileStore:
    """每测隔离的 SqliteProfileStore。"""
    return SqliteProfileStore(tmp_db_path)


@pytest.fixture
def manager(store) -> UserProfileManager:
    """默认 α=0.1、无 segmenter 的 manager。"""
    return UserProfileManager(store, alpha=0.1)


# -- get_or_create -------------------------------------------------------


def test_get_or_create_new_user_is_cold_start(manager):
    """DoD6：新用户置 is_cold_start=True、data_confidence=0.3 并已持久化。"""
    profile = manager.get_or_create("u-new")

    assert isinstance(profile, BaseProfile)
    assert profile.user_id == "u-new"
    assert profile.metadata["is_cold_start"] is True
    assert profile.metadata["data_confidence"] == 0.3
    # 已落库
    assert manager._store.exists("u-new") is True


def test_get_or_create_existing_user_loads_from_store(manager, store):
    """命中 store 时从 from_dict 重建（不重置为冷启动）。"""
    seed = BaseProfile("u-exist")
    seed.metadata["is_cold_start"] = False
    seed.dynamic_features["carbon_sensitivity"] = 0.9
    store.save("u-exist", seed.to_dict())

    loaded = manager.get_or_create("u-exist")

    assert loaded.dynamic_features["carbon_sensitivity"] == 0.9
    assert loaded.metadata["is_cold_start"] is False


# -- incremental_update (EMA) -------------------------------------------


def test_incremental_update_ema_exact(manager):
    """DoD1：旧 0.5 + obs 1.0 @α=0.1 → 0.55（精确）。"""
    manager.get_or_create("u-ema")  # 默认 carbon_sensitivity=0.5

    updated = manager.incremental_update("u-ema", {"carbon": 1.0})

    assert updated.dynamic_features["carbon_sensitivity"] == pytest.approx(0.55)


def test_incremental_update_ema_multi_dim(manager):
    """多维 observed 各自独立 EMA。"""
    manager.get_or_create("u-multi")  # 全 0.5

    updated = manager.incremental_update("u-multi", {"carbon": 1.0, "cost": 0.0})

    # carbon: 0.1*1 + 0.9*0.5 = 0.55 ; cost: 0.1*0 + 0.9*0.5 = 0.45
    assert updated.dynamic_features["carbon_sensitivity"] == pytest.approx(0.55)
    assert updated.dynamic_features["cost_sensitivity"] == pytest.approx(0.45)
    # time 未在 observed 中 → 不变
    assert updated.dynamic_features["time_sensitivity"] == pytest.approx(0.5)


def test_incremental_update_weights_normalized(manager):
    """DoD3：更新后 preference_weights 归一（和≈1）。"""
    manager.get_or_create("u-w")
    updated = manager.incremental_update("u-w", {"carbon": 1.0})

    assert sum(updated.preference_weights.values()) == pytest.approx(1.0)
    # 权重应由敏感度派生：carbon 升高后其权重应为最大
    assert updated.preference_weights["carbon"] == max(updated.preference_weights.values())


def test_incremental_update_counters(manager):
    """DoD4：interaction_count 递增、data_confidence 上升、last_updated 被写。"""
    p0 = manager.get_or_create("u-c")
    c0 = p0.metadata["interaction_count"]
    conf0 = p0.metadata["data_confidence"]

    p1 = manager.incremental_update("u-c", {"carbon": 1.0})
    assert p1.metadata["interaction_count"] == c0 + 1
    assert p1.metadata["data_confidence"] > conf0
    assert p1.metadata["last_updated"] is not None

    p2 = manager.incremental_update("u-c", {"carbon": 1.0})
    assert p2.metadata["interaction_count"] == c0 + 2


def test_incremental_update_data_confidence_capped(manager):
    """data_confidence 不超过 1.0。"""
    manager.get_or_create("u-cap")
    for _ in range(50):
        p = manager.incremental_update("u-cap", {"carbon": 1.0})
    assert p.metadata["data_confidence"] == 1.0


def test_incremental_update_persisted(manager):
    """更新经 atomic_update 落库，再 load 可见。"""
    manager.get_or_create("u-persist")
    manager.incremental_update("u-persist", {"carbon": 1.0})

    reloaded = manager.get_or_create("u-persist")
    assert reloaded.dynamic_features["carbon_sensitivity"] == pytest.approx(0.55)


# -- apply_feedback ------------------------------------------------------


def test_apply_feedback_positive_increments(manager):
    """DoD2：正信号 +0.05。"""
    manager.get_or_create("u-fb")  # carbon 0.5
    updated = manager.apply_feedback("u-fb", {"carbon": 1.0})
    assert updated.dynamic_features["carbon_sensitivity"] == pytest.approx(0.55)


def test_apply_feedback_negative_decrements(manager):
    """DoD2：负信号 -0.05。"""
    manager.get_or_create("u-fb2")  # cost 0.5
    updated = manager.apply_feedback("u-fb2", {"cost": -1.0})
    assert updated.dynamic_features["cost_sensitivity"] == pytest.approx(0.45)


def test_apply_feedback_clamps_upper_bound(manager, store):
    """DoD2：越界裁剪到上界 1.0。"""
    seed = BaseProfile("u-hi")
    seed.dynamic_features["carbon_sensitivity"] = 0.99
    store.save("u-hi", seed.to_dict())

    updated = manager.apply_feedback("u-hi", {"carbon": 1.0})  # 0.99+0.05=1.04 → 1.0
    assert updated.dynamic_features["carbon_sensitivity"] == 1.0


def test_apply_feedback_clamps_lower_bound(manager, store):
    """DoD2：越界裁剪到下界 0.0。"""
    seed = BaseProfile("u-lo")
    seed.dynamic_features["cost_sensitivity"] = 0.02
    store.save("u-lo", seed.to_dict())

    updated = manager.apply_feedback("u-lo", {"cost": -1.0})  # 0.02-0.05=-0.03 → 0.0
    assert updated.dynamic_features["cost_sensitivity"] == 0.0


def test_apply_feedback_ignores_zero_signal(manager):
    """信号为 0 的维度不动。"""
    manager.get_or_create("u-z")
    updated = manager.apply_feedback("u-z", {"carbon": 0.0, "cost": 1.0})
    assert updated.dynamic_features["carbon_sensitivity"] == pytest.approx(0.5)
    assert updated.dynamic_features["cost_sensitivity"] == pytest.approx(0.55)


def test_apply_feedback_counters_and_weights(manager):
    """apply_feedback 同样递增计数并归一权重。"""
    p0 = manager.get_or_create("u-fbc")
    c0 = p0.metadata["interaction_count"]
    updated = manager.apply_feedback("u-fbc", {"carbon": 1.0})
    assert updated.metadata["interaction_count"] == c0 + 1
    assert sum(updated.preference_weights.values()) == pytest.approx(1.0)


# -- segmenter -----------------------------------------------------------


def test_segmenter_invoked_on_incremental_update(store):
    """DoD5：提供 segmenter 时 metadata["segment"] 被重算。"""
    calls: list[str] = []

    def stub_segmenter(profile: BaseProfile) -> str:
        calls.append(profile.user_id)
        return "green_warrior"

    mgr = UserProfileManager(store, segmenter=stub_segmenter, alpha=0.1)
    mgr.get_or_create("u-seg")
    updated = mgr.incremental_update("u-seg", {"carbon": 1.0})

    assert calls  # segmenter 被调用
    assert updated.metadata["segment"] == "green_warrior"


def test_segmenter_invoked_on_apply_feedback(store):
    """apply_feedback 路径同样调用 segmenter。"""
    calls: list[str] = []

    def stub_segmenter(profile: BaseProfile) -> str:
        calls.append(profile.user_id)
        return "cost_saver"

    mgr = UserProfileManager(store, segmenter=stub_segmenter, alpha=0.1)
    mgr.get_or_create("u-seg2")
    updated = mgr.apply_feedback("u-seg2", {"cost": 1.0})

    assert calls
    assert updated.metadata["segment"] == "cost_saver"


def test_no_segmenter_leaves_segment_unchanged(manager):
    """无 segmenter 时 segment 保持 None（默认）。"""
    manager.get_or_create("u-noseg")
    updated = manager.incremental_update("u-noseg", {"carbon": 1.0})
    assert updated.metadata["segment"] is None


# -- 并发 ----------------------------------------------------------------


def test_concurrent_incremental_update_no_lost_update(manager):
    """DoD7：8 线程各 incremental_update N 次，interaction_count 最终 = 总次数。

    atomic_update 的锁+事务保证 read-modify-write 不丢更新。
    """
    manager.get_or_create("u-race")

    n_threads = 8
    updates_per_thread = 20
    expected = n_threads * updates_per_thread

    barrier = threading.Barrier(n_threads)
    errors: list[Exception] = []

    def worker() -> None:
        try:
            barrier.wait()
            for _ in range(updates_per_thread):
                manager.incremental_update("u-race", {"carbon": 1.0})
        except Exception as exc:  # pragma: no cover - 仅并发异常诊断
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(n_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors, f"并发线程异常: {errors}"

    final = manager.get_or_create("u-race")
    assert final.metadata["interaction_count"] == expected
