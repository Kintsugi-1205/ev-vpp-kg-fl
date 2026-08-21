"""P4-4 strategy 端点 + 状态机测试。

DoD 覆盖:
- create 返回非空 strategy_id
- get 按 ID 读取，数据与创建时一致
- 状态机: pending → active → cancelled（正向路径）
- 终态保护: cancelled 不允许 adjust / cancel（ValueError）
- adjust 派生新策略（derived_from=原ID），原策略不变
- 确定性 ID: 同输入 → 同 strategy_id
- 持久化: 新 StrategyStore 实例能读到先前写入的数据
"""

from __future__ import annotations

import pytest

from ev_charging.recsys.strategy import Strategy, StrategyState, StrategyStore


# --------------------------------------------------------------------------
# create / get
# --------------------------------------------------------------------------


@pytest.mark.unit
def test_create_strategy_returns_id(tmp_db_path):
    store = StrategyStore(tmp_db_path)
    strategy = store.create(user_id="u1", params={"mode": "eco"})
    assert strategy.strategy_id
    assert isinstance(strategy.strategy_id, str)
    assert strategy.strategy_id.startswith("STG-")


@pytest.mark.unit
def test_get_strategy_by_id(tmp_db_path):
    store = StrategyStore(tmp_db_path)
    created = store.create(user_id="u1", params={"mode": "eco", "weight": 0.8})
    fetched = store.get(created.strategy_id)

    assert fetched is not None
    assert fetched.strategy_id == created.strategy_id
    assert fetched.user_id == "u1"
    assert fetched.params == {"mode": "eco", "weight": 0.8}
    assert fetched.state == StrategyState.pending


# --------------------------------------------------------------------------
# 状态机
# --------------------------------------------------------------------------


@pytest.mark.unit
def test_state_pending_to_active(tmp_db_path):
    store = StrategyStore(tmp_db_path)
    created = store.create(user_id="u1", params={"mode": "eco"})
    assert created.state == StrategyState.pending

    activated = store.activate(created.strategy_id)
    assert activated.state == StrategyState.active


@pytest.mark.unit
def test_state_active_to_cancelled(tmp_db_path):
    store = StrategyStore(tmp_db_path)
    created = store.create(user_id="u1", params={})
    store.activate(created.strategy_id)

    cancelled = store.cancel(created.strategy_id)
    assert cancelled.state == StrategyState.cancelled


@pytest.mark.unit
def test_cancel_is_terminal(tmp_db_path):
    """cancelled 状态不允许再 adjust 或 cancel —— 抛 ValueError。"""
    store = StrategyStore(tmp_db_path)
    created = store.create(user_id="u1", params={})
    store.activate(created.strategy_id)
    store.cancel(created.strategy_id)

    with pytest.raises(ValueError, match="terminal"):
        store.cancel(created.strategy_id)

    with pytest.raises(ValueError, match="terminal"):
        store.adjust(created.strategy_id, {"new": "params"})


@pytest.mark.unit
def test_completed_is_terminal(tmp_db_path):
    """completed 状态同样不允许再 adjust 或 cancel。"""
    store = StrategyStore(tmp_db_path)
    created = store.create(user_id="u1", params={})
    store.activate(created.strategy_id)
    store.complete(created.strategy_id)

    with pytest.raises(ValueError, match="terminal"):
        store.adjust(created.strategy_id, {"new": "params"})

    with pytest.raises(ValueError, match="terminal"):
        store.cancel(created.strategy_id)


# --------------------------------------------------------------------------
# adjust（派生新策略）
# --------------------------------------------------------------------------


@pytest.mark.unit
def test_adjust_creates_derived_strategy(tmp_db_path):
    store = StrategyStore(tmp_db_path)
    original = store.create(user_id="u1", params={"weight": 0.5})
    store.activate(original.strategy_id)

    adjusted = store.adjust(original.strategy_id, {"weight": 0.9})

    # 新策略 ID 不同
    assert adjusted.strategy_id != original.strategy_id
    # 新策略的 derived_from 指向原策略
    assert adjusted.derived_from == original.strategy_id
    # 新策略的参数是新传入的
    assert adjusted.params == {"weight": 0.9}
    # 新策略状态为 pending（新生命周期）
    assert adjusted.state == StrategyState.pending

    # 原策略不变（仍在数据库里保持原样）
    original_after = store.get(original.strategy_id)
    assert original_after is not None
    assert original_after.params == {"weight": 0.5}


# --------------------------------------------------------------------------
# 确定性 ID
# --------------------------------------------------------------------------


@pytest.mark.unit
def test_strategy_id_deterministic(tmp_db_path):
    """同 user_id + 同 params + 同时间戳 → 同 strategy_id。"""
    from unittest.mock import patch

    fixed_time = "2026-06-14T12:00:00+00:00"

    store = StrategyStore(tmp_db_path)
    with patch("ev_charging.recsys.strategy._utc_now_iso", return_value=fixed_time):
        s1 = store.create(user_id="u1", params={"mode": "eco"})

    # 第二次调用同参数
    with patch("ev_charging.recsys.strategy._utc_now_iso", return_value=fixed_time):
        s2 = store.create(user_id="u1", params={"mode": "eco"})

    assert s1.strategy_id == s2.strategy_id


# --------------------------------------------------------------------------
# 持久化（跨连接）
# --------------------------------------------------------------------------


@pytest.mark.unit
def test_strategy_persists_across_connections(tmp_db_path):
    """写入后关闭，新 StrategyStore 实例仍能读到。"""
    store1 = StrategyStore(tmp_db_path)
    created = store1.create(user_id="u1", params={"persist": True})
    sid = created.strategy_id

    # 新实例（模拟新连接 / 新进程）
    store2 = StrategyStore(tmp_db_path)
    fetched = store2.get(sid)

    assert fetched is not None
    assert fetched.strategy_id == sid
    assert fetched.user_id == "u1"
    assert fetched.params == {"persist": True}


# --------------------------------------------------------------------------
# activate 状态校验
# --------------------------------------------------------------------------


@pytest.mark.unit
def test_activate_non_pending_raises(tmp_db_path):
    """只有 pending 才能 activate；active/cancelled/completed 再 activate 抛 ValueError。"""
    store = StrategyStore(tmp_db_path)
    created = store.create(user_id="u1", params={})
    store.activate(created.strategy_id)

    with pytest.raises(ValueError):
        store.activate(created.strategy_id)
