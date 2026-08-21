"""碳积分账本 — append-only JSONL 积分流水（Phase 23C, T3-1）。

复刻 credit/anti_double_count.py 的约定：
- 用户标识单向哈希匿名化（明文不落盘）；
- txn_id 确定性派生（同输入→同 ID），重复入账按 txn_id 去重；
- JSONL 追加写、损坏行读时跳过。

一条流水 = 单个用户的一次带符号积分变动（发放为正、核销为负）。
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone

_NAMESPACE = "vpp-ev-lca:points"

VALID_KINDS = ("issue", "redeem", "transfer")


def _anon(identifier: str) -> str:
    """单向哈希匿名化（对齐 anti_double_count._hash_identifier）。"""
    return hashlib.sha256(f"{_NAMESPACE}:{identifier}".encode()).hexdigest()[:16]


def _txn_id(user_hash: str, kind: str, delta: int, source: str, ref: str) -> str:
    """确定性事务 ID（同输入→同 ID，用于防双发去重）。"""
    raw = json.dumps([_NAMESPACE, user_hash, kind, delta, source, ref], ensure_ascii=False)
    digest = hashlib.sha256(raw.encode()).hexdigest()[:24]
    return f"PTS-{digest}"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class PointsLedger:
    """append-only 积分流水账本，落地为 JSONL。

    性能：txn_id 查重经进程内索引缓存（``_txn_index``）O(1) 命中；首次访问
    才全量回放 JSONL，写盘后增量维护，避免随记录增长退化（P1 修复）。
    """

    def __init__(self, ledger_path: str):
        self._path = ledger_path
        parent = os.path.dirname(self._path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        # 延迟加载：首次查重才回放 JSONL 构建 set；之后写盘增量更新
        self._txn_index: set[str] | None = None

    # -- 写 --------------------------------------------------------------

    def record(
        self,
        user: str,
        delta: int,
        kind: str,
        source: str = "",
        ref: str = "",
        issued_at: str = None,
    ) -> dict:
        """记一笔积分变动。

        Returns:
            {"success": bool, "txn_id": str, "duplicate": bool}
        """
        if kind not in VALID_KINDS:
            raise ValueError(f"非法 kind: {kind}（允许 {VALID_KINDS}）")
        user_hash = _anon(user)
        txn_id = _txn_id(user_hash, kind, int(delta), source, ref)

        if self._exists(txn_id):
            return {"success": False, "txn_id": txn_id, "duplicate": True}

        event = {
            "txn_id": txn_id,
            "user_hash": user_hash,
            "delta": int(delta),
            "kind": kind,
            "source": source,
            "ref": ref,
            "issued_at": issued_at or _now_iso(),
        }
        with open(self._path, "a") as f:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")
        # 写盘成功后增量维护索引（保持与 JSONL 一致）
        if self._txn_index is not None:
            self._txn_index.add(txn_id)
        return {"success": True, "txn_id": txn_id, "duplicate": False}

    # -- 读 --------------------------------------------------------------

    def read_all(self) -> list:
        if not os.path.exists(self._path):
            return []
        events: list = []
        with open(self._path, "r") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    events.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        return events

    def history(self, user: str) -> list:
        user_hash = _anon(user)
        return [e for e in self.read_all() if e.get("user_hash") == user_hash]

    def balance(self, user: str) -> int:
        return sum(e["delta"] for e in self.history(user))

    # -- 内部 ------------------------------------------------------------

    def _load_index(self) -> set[str]:
        """延迟构建 txn_id 索引；首次查重触发回放，之后写盘增量维护。"""
        if self._txn_index is None:
            self._txn_index = {e["txn_id"] for e in self.read_all() if "txn_id" in e}
        return self._txn_index

    def _exists(self, txn_id: str) -> bool:
        return txn_id in self._load_index()
