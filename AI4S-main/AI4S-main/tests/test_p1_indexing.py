"""P1 性能修复：JSONL 全量扫描改索引。

覆盖：
- ``PointsLedger`` 进程内 txn_id 索引缓存（_exists O(1)）；
- ``registry_index`` SQLite 查重（O(log N)）+ ``anti_double_count`` 双写。
"""
from __future__ import annotations

import time

import pytest


# ---- PointsLedger 索引缓存 -------------------------------------------------


def test_points_ledger_dedup_uses_index(tmp_path):
    """重复 txn_id 经索引 O(1) 命中，不再 read_all。"""
    from carbon_trust.credit.points.points_ledger import PointsLedger

    ledger = PointsLedger(str(tmp_path / "p.jsonl"))
    ledger.record("alice", 100, "issue", source="carbon", ref="ep-1")

    # 强制索引已构建（首次 _exists 触发回放）
    assert ledger._txn_index is not None
    assert len(ledger._txn_index) == 1

    # 第二次（重复）查重应命中索引，不再回放 JSONL
    ledger._txn_index = None  # 模拟首次访问
    n_calls = {"read_all": 0}
    orig = ledger.read_all

    def counted():
        n_calls["read_all"] += 1
        return orig()

    ledger.read_all = counted
    # 第一次 _exists → _load_index 重建（read_all 调一次）
    ledger._exists("PTS-nonexistent")
    # 第二次 _exists → 应命中已构建索引（read_all 不应再被调用）
    ledger._exists("PTS-nonexistent")
    assert n_calls["read_all"] == 1, (
        f"Index reuse failed: read_all called {n_calls['read_all']} times, expected 1"
    )


def test_points_ledger_index_grows_on_record(tmp_path):
    """写盘后增量维护索引，不重放。"""
    from carbon_trust.credit.points.points_ledger import PointsLedger

    ledger = PointsLedger(str(tmp_path / "p.jsonl"))
    for i in range(5):
        ledger.record("alice", 10, "issue", source="carbon", ref=f"ep-{i}")

    # 索引已构建并随写盘增长
    assert ledger._txn_index is not None
    assert len(ledger._txn_index) == 5


# ---- registry_index SQLite -------------------------------------------------


def test_registry_index_add_and_exists(tmp_path):
    from carbon_trust.credit import registry_index

    d = str(tmp_path / "registry")
    registry_index.add("CREDIT-1", "2025-06-15", "2025-06-15T10:00Z", d)
    assert registry_index.exists("CREDIT-1", d) is True
    assert registry_index.exists("CREDIT-2", d) is False


def test_registry_index_idempotent_add(tmp_path):
    from carbon_trust.credit import registry_index

    d = str(tmp_path / "registry")
    registry_index.add("CREDIT-1", "2025-06-15", "t1", d)
    registry_index.add("CREDIT-1", "2025-06-15", "t2", d)  # INSERT OR IGNORE
    rows = registry_index.list_by_date("2025-06-15", d)
    assert len(rows) == 1


def test_anti_double_count_registers_into_index(tmp_path):
    """register_credit 写 JSONL + SQLite 双写；check_duplicate 走索引。"""
    from carbon_trust.credit.anti_double_count import (
        generate_unique_credit_id,
        register_credit,
        check_duplicate,
    )
    from carbon_trust.credit import registry_index

    d = str(tmp_path / "registry")
    rec = generate_unique_credit_id(
        episode_id=1, scenario="test", accounting_date="2025-06-15",
        charger_id="chgr-1", time_start="t1", time_end="t2", user_id="u1",
    )
    assert register_credit(rec, registry_dir=d) is True
    assert registry_index.exists(rec.credit_id, d) is True
    # 第二次（同 credit_id）查重走索引
    assert check_duplicate(rec, registry_dir=d) is True


def test_anti_double_count_backfill_from_jsonl(tmp_path):
    """backfill 把历史 JSONL 灌入 SQLite。"""
    from carbon_trust.credit.anti_double_count import (
        generate_unique_credit_id,
        register_credit,
        get_registered_credits,
    )
    from carbon_trust.credit import registry_index

    d = str(tmp_path / "registry")
    recs = [
        generate_unique_credit_id(
            episode_id=i, scenario="t", accounting_date="2025-06-15",
            charger_id=f"c{i}", time_start="t1", time_end="t2", user_id=f"u{i}",
        )
        for i in range(3)
    ]
    for r in recs:
        register_credit(r, registry_dir=d)

    # 模拟索引被清空（首次接入回填未跑过）
    import os
    os.remove(os.path.join(d, "index.sqlite"))

    # backfill 从 JSONL 重建
    n = registry_index.backfill(get_registered_credits("2025-06-15", d), d)
    assert n == 3
    for r in recs:
        assert registry_index.exists(r.credit_id, d)


# ---- 性能微基准（10^4 记录查重 < 1s）----------------------------------------


def test_points_ledger_dedup_perf_10k(tmp_path):
    """10^4 记录下查重应 << 1s（索引 O(1) 命中）。"""
    from carbon_trust.credit.points.points_ledger import PointsLedger

    ledger = PointsLedger(str(tmp_path / "p.jsonl"))
    for i in range(10_000):
        ledger.record("alice", 1, "issue", source="bench", ref=f"ep-{i}")

    t0 = time.time()
    # 重复查重（已存在）
    for i in range(1000):
        ledger._exists(f"PTS-{'0' * 24}")
    elapsed = time.time() - t0
    assert elapsed < 1.0, f"1000 次查重耗时 {elapsed:.3f}s > 1s"
