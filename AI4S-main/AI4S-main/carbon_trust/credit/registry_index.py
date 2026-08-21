"""credit_id 查重索引（SQLite）— anti_double_count 的性能后端。

历史问题：``anti_double_count.check_duplicate`` / ``get_registered_credits``
逐行全量扫描 JSONL，随记录增长查重退化为 O(N)，难支撑高并发实时结算。

设计：
- SQLite PRIMARY KEY (credit_id) 提供 O(log N) 查重；
- JSONL 仍保留为不可变审计快照（DB 与 JSONL 双写，可交叉核对）；
- 多进程写入需开 WAL 模式或外加文件锁；当前默认 WAL。
- 连接生命周期：每次操作显式 close（``with con`` 只管事务不管连接关闭）。
"""
from __future__ import annotations

import os
import sqlite3
from typing import Iterable

_SCHEMA = """
CREATE TABLE IF NOT EXISTS credits (
    credit_id TEXT PRIMARY KEY,
    accounting_date TEXT NOT NULL,
    registered_at TEXT NOT NULL,
    credited_kg REAL,
    grade TEXT,
    episode_id INTEGER,
    scenario TEXT,
    grid_region TEXT,
    charger_id_hash TEXT,
    time_window TEXT,
    user_hash TEXT
);
CREATE INDEX IF NOT EXISTS idx_credits_date ON credits(accounting_date);
"""


def _db(registry_dir: str) -> sqlite3.Connection:
    """打开并初始化 SQLite 连接（调用方负责显式 close）。

    注意：``with con`` 仅管理事务（commit/rollback），不关闭连接。
    调用方必须 ``con.close()`` 或用 try/finally 确保释放，避免 fd 泄漏。
    """
    os.makedirs(registry_dir, exist_ok=True)
    con = sqlite3.connect(os.path.join(registry_dir, "index.sqlite"))
    con.row_factory = sqlite3.Row
    con.executescript(_SCHEMA)
    # WAL：多读单写、读不阻塞写，适合 append-only 注册表
    con.execute("PRAGMA journal_mode=WAL")
    return con


def exists(credit_id: str, registry_dir: str) -> bool:
    """O(log N) 查重。"""
    con = _db(registry_dir)
    try:
        return (
            con.execute(
                "SELECT 1 FROM credits WHERE credit_id=?", (credit_id,)
            ).fetchone()
            is not None
        )
    finally:
        con.close()


def add(credit_id: str, accounting_date: str, registered_at: str, registry_dir: str) -> None:
    """插入索引项；PRIMARY KEY 冲突时忽略（幂等）。"""
    con = _db(registry_dir)
    try:
        con.execute(
            "INSERT OR IGNORE INTO credits(credit_id, accounting_date, registered_at) "
            "VALUES(?,?,?)",
            (credit_id, accounting_date, registered_at),
        )
        con.commit()
    finally:
        con.close()


def add_full(record: dict, registry_dir: str) -> None:
    """插入完整 CreditRecord（含业务字段 credited_kg / grade / 等）。

    与 JSONL 审计快照对齐：调用方写 JSONL 后调本函数双写索引，
    避免 list_by_date 与 JSONL fallback 的 schema 漂移。
    """
    con = _db(registry_dir)
    try:
        con.execute(
            """
            INSERT OR IGNORE INTO credits(
                credit_id, accounting_date, registered_at,
                credited_kg, grade, episode_id, scenario,
                grid_region, charger_id_hash, time_window, user_hash
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                record.get("credit_id"),
                record.get("accounting_date"),
                record.get("issued_at", ""),
                record.get("credited_kg"),
                record.get("grade"),
                record.get("episode_id"),
                record.get("scenario"),
                record.get("grid_region"),
                record.get("charger_id_hash"),
                record.get("time_window"),
                record.get("user_hash"),
            ),
        )
        con.commit()
    finally:
        con.close()


def list_by_date(accounting_date: str, registry_dir: str) -> list[dict]:
    """按日查询全部 credit 记录索引项（DB 视图，与 JSONL 一致）。

    返回完整字段（与 JSONL fallback schema 对齐），避免调用方按字段
    访问时 SQLite 路径与 JSONL 路径行为不一致。
    """
    con = _db(registry_dir)
    try:
        rows = con.execute(
            "SELECT credit_id, accounting_date, registered_at, "
            "       credited_kg, grade, episode_id, scenario, "
            "       grid_region, charger_id_hash, time_window, user_hash "
            "FROM credits WHERE accounting_date=? ORDER BY registered_at",
            (accounting_date,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        con.close()


def backfill(records: Iterable[dict], registry_dir: str) -> int:
    """一次性回填历史 JSONL 记录到 SQLite；返回新插入的行数。

    每条记录需含 ``credit_id`` / ``accounting_date`` / ``issued_at`` 字段；
    字段缺失时按容错策略跳过（与 JSONL 损坏行处理一致）。
    """
    n = 0
    con = _db(registry_dir)
    try:
        for r in records:
            cid = r.get("credit_id")
            date = r.get("accounting_date")
            if not cid or not date:
                continue
            cur = con.execute(
                """
                INSERT OR IGNORE INTO credits(
                    credit_id, accounting_date, registered_at,
                    credited_kg, grade, episode_id, scenario,
                    grid_region, charger_id_hash, time_window, user_hash
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    cid,
                    date,
                    r.get("issued_at", ""),
                    r.get("credited_kg"),
                    r.get("grade"),
                    r.get("episode_id"),
                    r.get("scenario"),
                    r.get("grid_region"),
                    r.get("charger_id_hash"),
                    r.get("time_window"),
                    r.get("user_hash"),
                ),
            )
            n += cur.rowcount
        con.commit()
    finally:
        con.close()
    return n


__all__ = ["exists", "add", "add_full", "list_by_date", "backfill"]
