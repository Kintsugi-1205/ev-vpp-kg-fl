"""P1-1 持久化基座测试：SqliteProfileStore + JsonlFeedbackLog + 确定性 ID。

DoD 覆盖:
- ProfileStore: save↔load 往返 / load 缺失返回 None / 部分更新深合并不丢字段 /
  幂等 / schema 自动建表 / tmp_path 隔离 / 并发写不损坏
- FeedbackLog: append 行+1 / 追加不改写历史 / 损坏行跳过 / read_for_user 过滤 /
  日期命名 .jsonl 文件 / 一行一 JSON 对象（与 trust/credit_registry 同构）
- ids: anon_hash 确定性+16位 / deterministic_id 确定性+前缀
"""

from __future__ import annotations

import json
import threading

import pytest

from ev_charging.recsys.protocols import FeedbackLog, ProfileStore
from ev_charging.recsys.storage import JsonlFeedbackLog, SqliteProfileStore
from ev_charging.recsys.storage.ids import anon_hash, deterministic_id


# --------------------------------------------------------------------------
# ids
# --------------------------------------------------------------------------


@pytest.mark.unit
def test_anon_hash_deterministic_16_chars():
    h1 = anon_hash("user_alice")
    h2 = anon_hash("user_alice")
    assert h1 == h2 and len(h1) == 16
    assert anon_hash("user_bob") != h1


@pytest.mark.unit
def test_deterministic_id_stable_with_prefix():
    a = deterministic_id("FB", "alice", "strat_1", "2026-06-14")
    b = deterministic_id("FB", "alice", "strat_1", "2026-06-14")
    assert a == b and a.startswith("FB-")
    assert deterministic_id("FB", "alice", "strat_2", "2026-06-14") != a


@pytest.mark.unit
def test_deterministic_id_no_collision_across_separator(tmp_db_path):
    """组件含分隔符不得碰撞：('a|b','c') 与 ('a','b|c') 必须产出不同 ID。"""
    a = deterministic_id("FB", "a|b", "c")
    b = deterministic_id("FB", "a", "b|c")
    assert a != b


# --------------------------------------------------------------------------
# SqliteProfileStore
# --------------------------------------------------------------------------


@pytest.mark.unit
def test_profile_store_protocol_conformance(tmp_db_path):
    store = SqliteProfileStore(tmp_db_path)
    assert isinstance(store, ProfileStore)


@pytest.mark.unit
def test_profile_save_load_round_trip(tmp_db_path):
    store = SqliteProfileStore(tmp_db_path)
    profile = {
        "user_id": "alice",
        "dynamic_features": {"carbon_sensitivity": 0.8, "cost_sensitivity": 0.3},
        "preference_weights": {"carbon": 0.5, "cost": 0.3, "time": 0.2},
        "metadata": {"segment": "carbon_conscious", "interaction_count": 5},
    }
    store.save("alice", profile)
    assert store.load("alice") == profile


@pytest.mark.unit
def test_profile_load_missing_returns_none(tmp_db_path):
    store = SqliteProfileStore(tmp_db_path)
    assert store.load("nobody") is None
    assert store.exists("nobody") is False


@pytest.mark.unit
def test_profile_update_deep_merge_keeps_untouched_fields(tmp_db_path):
    store = SqliteProfileStore(tmp_db_path)
    store.save("alice", {
        "dynamic_features": {"carbon_sensitivity": 0.5, "cost_sensitivity": 0.5},
        "metadata": {"segment": "balanced", "interaction_count": 1},
    })
    merged = store.update("alice", {"dynamic_features": {"carbon_sensitivity": 0.9}})
    # 只更新了 carbon，cost 与 metadata 不丢
    assert merged["dynamic_features"]["carbon_sensitivity"] == 0.9
    assert merged["dynamic_features"]["cost_sensitivity"] == 0.5
    assert merged["metadata"]["segment"] == "balanced"
    assert store.load("alice") == merged


@pytest.mark.unit
def test_profile_save_is_idempotent(tmp_db_path):
    store = SqliteProfileStore(tmp_db_path)
    profile = {"dynamic_features": {"carbon_sensitivity": 0.7}}
    store.save("alice", profile)
    store.save("alice", profile)
    assert store.load("alice") == profile


@pytest.mark.unit
def test_profile_schema_auto_created(tmp_db_path):
    # 全新路径，无需手动建表
    assert not tmp_db_path.exists()
    store = SqliteProfileStore(tmp_db_path)
    store.save("a", {"x": 1})
    assert tmp_db_path.exists()


@pytest.mark.integration
def test_profile_concurrent_writes_no_corruption(tmp_db_path):
    store = SqliteProfileStore(tmp_db_path)

    def writer(uid: str):
        for i in range(10):
            store.save(uid, {"dynamic_features": {"carbon_sensitivity": i / 10}})

    threads = [threading.Thread(target=writer, args=(f"u{n}",)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # 8 个 user 全部可读且最后一次写入(0.9)生效，库未损坏
    for n in range(8):
        prof = store.load(f"u{n}")
        assert prof is not None
        assert prof["dynamic_features"]["carbon_sensitivity"] == 0.9


@pytest.mark.unit
def test_profile_store_closes_connections(tmp_db_path, monkeypatch):
    """每次操作后连接必须关闭，否则句柄泄漏（with sqlite3 不会 close）。"""
    import sqlite3 as _sqlite

    import ev_charging.recsys.storage.sqlite_profile_store as mod

    real_connect = mod.sqlite3.connect
    conns: list = []

    def tracking(*a, **k):
        c = real_connect(*a, **k)
        conns.append(c)
        return c

    monkeypatch.setattr(mod.sqlite3, "connect", tracking)

    store = mod.SqliteProfileStore(tmp_db_path)  # _ensure_schema 连一次
    store.save("a", {"x": 1})
    store.load("a")
    store.exists("a")

    assert len(conns) >= 3
    still_open = 0
    for c in conns:
        try:
            c.execute("SELECT 1")
            still_open += 1
            c.close()
        except _sqlite.ProgrammingError:
            pass  # 已关闭
    assert still_open == 0, f"{still_open}/{len(conns)} 连接未关闭（句柄泄漏）"


@pytest.mark.integration
def test_atomic_update_concurrent_no_lost_update(tmp_db_path):
    """并发 atomic_update 同一 user 不丢更新（EMA 式 read-modify-write 的原子保证）。

    8 线程各对计数器 +1 共 50 次，期望最终 = 400。
    transform 在锁+事务内读旧值，故无 lost update。
    """
    store = SqliteProfileStore(tmp_db_path)
    store.save("counter_user", {"n": 0})

    def bump():
        for _ in range(50):
            store.atomic_update("counter_user", lambda p: {**p, "n": p.get("n", 0) + 1})

    threads = [threading.Thread(target=bump) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert store.load("counter_user")["n"] == 8 * 50


@pytest.mark.integration
def test_update_concurrent_different_fields_no_loss(tmp_db_path):
    """并发 update(dict) 写不同字段，两者都不丢（合并原子性）。"""
    store = SqliteProfileStore(tmp_db_path)
    store.save("u", {"dynamic_features": {}})

    def writer(field: str):
        for i in range(30):
            store.update("u", {"dynamic_features": {field: i}})

    ta = threading.Thread(target=writer, args=("carbon",))
    tb = threading.Thread(target=writer, args=("cost",))
    ta.start(); tb.start(); ta.join(); tb.join()

    df = store.load("u")["dynamic_features"]
    # 两个字段都存活（最后一次写入值 29），无相互覆盖丢失
    assert df["carbon"] == 29 and df["cost"] == 29


@pytest.mark.unit
def test_deep_merge_no_reference_sharing():
    """_deep_merge 返回值不得与入参共享嵌套引用（不可变承诺）。"""
    from ev_charging.recsys.storage.sqlite_profile_store import _deep_merge

    base = {"nested": {"a": 1}, "x": 10}
    patch = {"x": 20, "extra": {"e": [1, 2]}}
    out = _deep_merge(base, patch)

    # 修改返回值的嵌套部分，不得污染 base 或 patch
    out["nested"]["a"] = 999
    out["extra"]["e"].append(3)
    assert base["nested"]["a"] == 1, "与 base 共享引用"
    assert patch["extra"]["e"] == [1, 2], "与 patch 共享引用"
    # 合并语义正确
    assert out["x"] == 20 and out["nested"]["a"] == 999 and out["extra"]["e"] == [1, 2, 3]


# --------------------------------------------------------------------------
# JsonlFeedbackLog
# --------------------------------------------------------------------------


@pytest.mark.unit
def test_feedback_log_protocol_conformance(tmp_path):
    log = JsonlFeedbackLog(tmp_path / "feedback")
    assert isinstance(log, FeedbackLog)


@pytest.mark.unit
def test_feedback_append_increments_and_reads_back(tmp_path):
    log = JsonlFeedbackLog(tmp_path / "feedback")
    assert log.read_all() == []
    log.append({"feedback_id": "FB-1", "user_hash": "h1", "rating": 5, "issued_at": "2026-06-14T10:00:00"})
    log.append({"feedback_id": "FB-2", "user_hash": "h2", "rating": 2, "issued_at": "2026-06-14T11:00:00"})
    events = log.read_all()
    assert len(events) == 2
    assert events[0]["feedback_id"] == "FB-1"
    assert events[1]["rating"] == 2


@pytest.mark.unit
def test_feedback_append_only_does_not_rewrite_history(tmp_path):
    log = JsonlFeedbackLog(tmp_path / "feedback")
    log.append({"feedback_id": "FB-1", "issued_at": "2026-06-14T10:00:00", "v": "orig"})
    first_snapshot = log.read_all()
    log.append({"feedback_id": "FB-2", "issued_at": "2026-06-14T10:05:00", "v": "new"})
    after = log.read_all()
    # 历史首条不变
    assert after[0] == first_snapshot[0]
    assert len(after) == 2


@pytest.mark.unit
def test_feedback_corrupt_line_skipped(tmp_path):
    log_dir = tmp_path / "feedback"
    log = JsonlFeedbackLog(log_dir)
    log.append({"feedback_id": "FB-1", "issued_at": "2026-06-14T10:00:00"})
    # 手工注入损坏行
    bad_file = next(log_dir.glob("*.jsonl"))
    with open(bad_file, "a", encoding="utf-8") as f:
        f.write("{ this is not valid json\n")
    log.append({"feedback_id": "FB-2", "issued_at": "2026-06-14T10:05:00"})
    events = log.read_all()
    assert [e["feedback_id"] for e in events] == ["FB-1", "FB-2"]  # 跳过损坏行不崩


@pytest.mark.unit
def test_feedback_read_for_user_filters(tmp_path):
    log = JsonlFeedbackLog(tmp_path / "feedback")
    log.append({"feedback_id": "FB-1", "user_hash": "alice", "issued_at": "2026-06-14T10:00:00"})
    log.append({"feedback_id": "FB-2", "user_hash": "bob", "issued_at": "2026-06-14T10:01:00"})
    log.append({"feedback_id": "FB-3", "user_hash": "alice", "issued_at": "2026-06-14T10:02:00"})
    alice = log.read_for_user("alice")
    assert {e["feedback_id"] for e in alice} == {"FB-1", "FB-3"}


@pytest.mark.unit
def test_feedback_files_are_date_named_jsonl(tmp_path):
    log = JsonlFeedbackLog(tmp_path / "feedback")
    log.append({"feedback_id": "FB-1", "issued_at": "2026-06-14T10:00:00"})
    files = list((tmp_path / "feedback").glob("*.jsonl"))
    assert len(files) == 1
    assert files[0].name == "2026-06-14.jsonl"  # 日期命名，对齐 credit_registry
    # 一行一 JSON 对象
    lines = files[0].read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["feedback_id"] == "FB-1"


@pytest.mark.unit
def test_feedback_malformed_timestamp_falls_back_to_valid_date(tmp_path):
    """畸形 issued_at 不得产出垃圾命名文件，应回退到合法日期文件名。"""
    import re

    log = JsonlFeedbackLog(tmp_path / "feedback")
    log.append({"feedback_id": "FB-X", "issued_at": "not-a-date!!"})
    files = list((tmp_path / "feedback").glob("*.jsonl"))
    assert len(files) == 1
    # 文件名必须是合法 YYYY-MM-DD.jsonl，而非 'not-a-date.jsonl'
    assert re.match(r"^\d{4}-\d{2}-\d{2}\.jsonl$", files[0].name), files[0].name
    assert log.read_all()[0]["feedback_id"] == "FB-X"


@pytest.mark.integration
def test_feedback_concurrent_append_no_loss(tmp_path):
    log = JsonlFeedbackLog(tmp_path / "feedback")

    def appender(tid: int):
        for i in range(20):
            log.append({"feedback_id": f"FB-{tid}-{i}", "issued_at": "2026-06-14T10:00:00"})

    threads = [threading.Thread(target=appender, args=(t,)) for t in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    events = log.read_all()
    assert len(events) == 100  # 5*20 全部落盘，无丢失
    # 全部为合法 JSON 行（无交错损坏）
    assert all("feedback_id" in e for e in events)
