"""T2-3 零知识 green_ratio 断言测试（Phase 23B）。

green_ratio ≥ threshold → can_prove True 且 verify True；< threshold → can_prove False；
断言对象不含 green_ratio 明文；HMAC 签名绑定承诺。
"""
from __future__ import annotations

import json

from carbon_trust.trust.zkp.zk_assertion import (
    create_zk_green_ratio_assertion,
    verify_zk_green_ratio_assertion,
)


class TestCanProve:
    def test_above_threshold_provable(self):
        obj = create_zk_green_ratio_assertion(0.85, threshold=0.30, episode_id=1)
        assert obj["can_prove"] is True
        assert verify_zk_green_ratio_assertion(obj) is True

    def test_at_threshold_provable(self):
        obj = create_zk_green_ratio_assertion(0.30, threshold=0.30, episode_id=1)
        assert obj["can_prove"] is True
        assert verify_zk_green_ratio_assertion(obj) is True

    def test_below_threshold_not_provable(self):
        obj = create_zk_green_ratio_assertion(0.10, threshold=0.30, episode_id=1)
        assert obj["can_prove"] is False
        assert verify_zk_green_ratio_assertion(obj) is False


class TestZeroKnowledge:
    def test_statement_reveals_only_threshold(self):
        obj = create_zk_green_ratio_assertion(0.873, threshold=0.30, episode_id=7)
        assert "30%" in obj["statement"]
        # 精确 green_ratio 不出现在人读语句中
        assert "0.873" not in obj["statement"]
        assert "87.3" not in obj["statement"]

    def test_no_witness_in_small_int_fields(self):
        # value(per-mille)=873 不应作为结构化小整数字段出现
        # （commitment/proof 中的大整数是承诺/证明，按定义不泄露 value）
        obj = create_zk_green_ratio_assertion(0.873, threshold=0.30)
        small_ints = _collect_small_ints(obj, max_abs=10_000)
        assert 873 not in small_ints

    def test_randomized_hiding(self):
        # 同 ratio 两次断言 → 不同承诺（新随机致盲）且都验证通过
        a = create_zk_green_ratio_assertion(0.873, threshold=0.30)
        b = create_zk_green_ratio_assertion(0.873, threshold=0.30)
        assert a["commitment"] != b["commitment"]
        assert verify_zk_green_ratio_assertion(a) is True
        assert verify_zk_green_ratio_assertion(b) is True

    def test_commitment_present_no_blinding(self):
        obj = create_zk_green_ratio_assertion(0.85, threshold=0.30)
        assert obj["commitment"] is not None
        assert "blinding" not in json.dumps(obj)


def _collect_small_ints(obj, max_abs: int) -> set:
    """递归收集结构中绝对值 ≤ max_abs 的整数（排除大整数承诺/响应）。"""
    found = set()
    if isinstance(obj, bool):
        return found
    if isinstance(obj, int):
        if abs(obj) <= max_abs:
            found.add(obj)
    elif isinstance(obj, dict):
        for v in obj.values():
            found |= _collect_small_ints(v, max_abs)
    elif isinstance(obj, list):
        for item in obj:
            found |= _collect_small_ints(item, max_abs)
    return found


class TestTamper:
    def test_tampered_proof_fails(self):
        obj = create_zk_green_ratio_assertion(0.85, threshold=0.30)
        obj["proof"]["components"][0]["or_proofs"][0]["s0"] += 1
        assert verify_zk_green_ratio_assertion(obj) is False

    def test_swapped_commitment_fails(self):
        obj = create_zk_green_ratio_assertion(0.85, threshold=0.30)
        obj["commitment"] = obj["commitment"] + 1
        assert verify_zk_green_ratio_assertion(obj) is False
