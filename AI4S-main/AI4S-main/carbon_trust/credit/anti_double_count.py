"""
Anti-Double-Counting
====================
Prevents the same charging session's carbon reduction from being claimed
by multiple systems or multiple times.

Mechanism:
- Each credit gets a globally unique ID composed of:
  {grid_region}:{charger_id_hash}:{time_window}:{user_hash}
- Credits are stored in a local registry (append-only log)
- Before issuing a new credit, check if a credit with the same
  charging session identifier already exists

For production:
- This local registry should be replaced by a distributed registry
  (e.g., blockchain, or a central carbon credit registry)
"""

import hashlib
import json
import os
from datetime import datetime, timezone
from dataclasses import dataclass, asdict
from typing import Optional

@dataclass
class CreditRecord:
    """A carbon credit record with unique ID and anti-double-count fields."""
    credit_id: str           # Globally unique ID
    episode_id: int
    scenario: str
    accounting_date: str
    grid_region: str
    charger_id_hash: str     # Hash of charger identifier (privacy-preserving)
    time_window: str         # ISO8601 period (start/end)
    user_hash: str           # Hash of user identifier (privacy-preserving)
    credited_kg: float
    grade: str
    issued_at: str           # ISO8601

CREDIT_REGISTRY_DIR = "trust/credit_registry"

def _hash_identifier(identifier: str) -> str:
    """One-way hash of an identifier for privacy."""
    return hashlib.sha256(f"vpp-ev-lca:{identifier}".encode()).hexdigest()[:16]

def generate_unique_credit_id(
    episode_id: int,
    scenario: str,
    accounting_date: str,
    grid_region: str = "cn-east-shanghai",
    charger_id: str = "",
    time_start: str = "",
    time_end: str = "",
    user_id: str = "",
) -> CreditRecord:
    """Generate a unique credit record for a charging session.

    The credit ID is deterministically derived from the session attributes,
    so the same session always produces the same ID (enabling duplicate detection).
    """
    charger_hash = _hash_identifier(charger_id) if charger_id else _hash_identifier(f"ep-{episode_id}")
    user_hash = _hash_identifier(user_id) if user_id else _hash_identifier(f"user-{episode_id}")
    time_window = f"{time_start}/{time_end}" if time_start and time_end else f"{accounting_date}T00:00/{accounting_date}T23:59"

    # Deterministic ID: same inputs → same ID (for duplicate detection)
    id_components = f"{grid_region}:{charger_hash}:{time_window}:{episode_id}:{scenario}"
    credit_id = hashlib.sha256(id_components.encode()).hexdigest()[:24]
    # Make it human-readable with prefix
    credit_id = f"CREDIT-{credit_id}"

    return CreditRecord(
        credit_id=credit_id,
        episode_id=episode_id,
        scenario=scenario,
        accounting_date=accounting_date,
        grid_region=grid_region,
        charger_id_hash=charger_hash,
        time_window=time_window,
        user_hash=user_hash,
        credited_kg=0.0,  # filled later
        grade="",  # filled later
        issued_at=datetime.now(timezone.utc).isoformat(),
    )

def check_duplicate(credit_record: CreditRecord, registry_dir: str = CREDIT_REGISTRY_DIR) -> bool:
    """Check if a credit with the same ID already exists in the registry.

    性能：O(log N) 经 SQLite ``index.sqlite`` 查重；JSONL 仍为审计快照。
    回退策略：若 SQLite 文件不可用（权限/磁盘满等），降级扫描 JSONL 保证可用性。

    Returns:
        True if duplicate found (credit already issued), False if new.
    """
    try:
        from carbon_trust.credit import registry_index
        if registry_index.exists(credit_record.credit_id, registry_dir):
            return True
        # 索引未命中时回放当日 JSONL 防漂移（首次接入回填未跑、DB 损坏等极端情况）
        if _jsonl_has_credit(credit_record, registry_dir):
            return True
        return False
    except Exception:
        # 索引不可用时降级 JSONL 扫描（保证防双计不失效）
        return _jsonl_has_credit(credit_record, registry_dir)


def _jsonl_has_credit(credit_record: CreditRecord, registry_dir: str) -> bool:
    """JSONL 兜底扫描（保留审计快照的最终可读性）。"""
    registry_path = os.path.join(registry_dir, f"{credit_record.accounting_date}.jsonl")
    if not os.path.exists(registry_path):
        return False
    with open(registry_path, 'r') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                existing = json.loads(line)
                if existing.get('credit_id') == credit_record.credit_id:
                    return True
            except json.JSONDecodeError:
                continue
    return False


def register_credit(credit_record: CreditRecord, registry_dir: str = CREDIT_REGISTRY_DIR) -> bool:
    """Register a credit in the append-only registry.

    写入策略：JSONL append-only 审计快照 + SQLite 索引同步双写。
    Returns:
        True if successfully registered, False if duplicate.
    """
    os.makedirs(registry_dir, exist_ok=True)

    if check_duplicate(credit_record, registry_dir):
        return False  # Duplicate — don't register

    registry_path = os.path.join(registry_dir, f"{credit_record.accounting_date}.jsonl")
    with open(registry_path, 'a') as f:
        f.write(json.dumps(asdict(credit_record), ensure_ascii=False) + '\n')
    # 同步写入 SQLite 索引（含完整业务字段，与 JSONL schema 对齐）；
    # 失败仅日志，不影响审计（下次 check_duplicate 仍会回放 JSONL）
    try:
        from carbon_trust.credit import registry_index
        registry_index.add_full(asdict(credit_record), registry_dir)
    except Exception as e:
        import logging
        logging.getLogger("carbon_trust.credit.anti_double_count").warning(
            "SQLite 索引写入失败 credit_id=%s: %s（JSONL 已写，下次会回填）",
            credit_record.credit_id, e,
        )
    return True

def get_registered_credits(accounting_date: str, registry_dir: str = CREDIT_REGISTRY_DIR) -> list[dict]:
    """Get all credits registered for a specific date.

    性能：优先读 SQLite 索引；不可用时回放 JSONL。

    返回 schema：与 JSONL 审计快照一致（含 credited_kg / grade / episode_id 等
    全字段），无论走 SQLite 还是 JSONL 路径都不变。
    """
    # 检查索引文件存在性 BEFORE 调 list_by_date（后者会自动建库导致永真判断）
    index_path = os.path.join(registry_dir, "index.sqlite")
    if os.path.exists(index_path):
        try:
            from carbon_trust.credit import registry_index
            indexed = registry_index.list_by_date(accounting_date, registry_dir)
            # 索引存在且有当日记录 → 直接返回
            if indexed:
                return indexed
            # 索引存在但当日无记录 → 直接返回空，避免无谓的 JSONL 扫描
            return []
        except Exception:
            pass  # 索引损坏 → 回退 JSONL
    # 索引文件不存在 / 兼容未跑过 backfill 的旧注册表 → 回放 JSONL
    registry_path = os.path.join(registry_dir, f"{accounting_date}.jsonl")
    if not os.path.exists(registry_path):
        return []

    credits = []
    with open(registry_path, 'r') as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    credits.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return credits
