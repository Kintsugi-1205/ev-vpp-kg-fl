"""P2 ZK 验证结果缓存：高并发下命中缓存避免重做群运算。"""
from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _reset_cache():
    """每条用例前清缓存，确保命中/未命中计数独立。"""
    from carbon_trust.trust.zkp.zk_assertion import reset_verify_cache
    reset_verify_cache()
    yield
    reset_verify_cache()


def test_verify_zk_assertion_round_trip():
    """证明 → 验证 通过。"""
    from carbon_trust.trust.zkp.zk_assertion import (
        create_zk_green_ratio_assertion,
        verify_zk_green_ratio_assertion,
    )

    obj = create_zk_green_ratio_assertion(0.55, threshold=0.30, episode_id=1)
    assert obj["can_prove"] is True
    assert verify_zk_green_ratio_assertion(obj) is True


def test_verify_cache_hits_on_repeat():
    """同一 commitment + proof 多次验签 → 第二次命中缓存。"""
    from carbon_trust.trust.zkp.zk_assertion import (
        create_zk_green_ratio_assertion,
        verify_zk_green_ratio_assertion,
        verify_cache_info,
    )

    obj = create_zk_green_ratio_assertion(0.55, threshold=0.30, episode_id=2)
    # 第一次：miss
    assert verify_zk_green_ratio_assertion(obj) is True
    hits0, misses0 = verify_cache_info()
    assert misses0 == 1 and hits0 == 0
    # 第二次：hit
    assert verify_zk_green_ratio_assertion(obj) is True
    hits1, misses1 = verify_cache_info()
    assert hits1 == 1 and misses1 == 1


def test_verify_cache_distinct_commitments_miss():
    """不同 commitment（不同 blinding）→ 不命中。"""
    from carbon_trust.trust.zkp.zk_assertion import (
        create_zk_green_ratio_assertion,
        verify_zk_green_ratio_assertion,
        verify_cache_info,
    )

    obj1 = create_zk_green_ratio_assertion(0.55, threshold=0.30, episode_id=10)
    obj2 = create_zk_green_ratio_assertion(0.55, threshold=0.30, episode_id=11)
    assert obj1["commitment"] != obj2["commitment"]  # 随机 blinding → 不同 commitment
    verify_zk_green_ratio_assertion(obj1)
    verify_zk_green_ratio_assertion(obj2)
    hits, misses = verify_cache_info()
    assert misses == 2 and hits == 0


def test_verify_cache_tamper_proof_changes_key():
    """篡改 proof 字段 → digest 变 → 不命中，重新验证。"""
    from carbon_trust.trust.zkp.zk_assertion import (
        create_zk_green_ratio_assertion,
        verify_zk_green_ratio_assertion,
        verify_cache_info,
    )
    import copy

    obj = create_zk_green_ratio_assertion(0.55, threshold=0.30, episode_id=20)
    verify_zk_green_ratio_assertion(obj)

    tampered = copy.deepcopy(obj)
    tampered["proof"]["lower"] = 999  # 改区间 → digest 变 → 验证失败
    result = verify_zk_green_ratio_assertion(tampered)
    assert result is False
    hits, misses = verify_cache_info()
    assert misses == 2 and hits == 0  # tampered miss + original miss
