#!/usr/bin/env python3
"""V1-5: 区块链存证完整性安全验证脚本

构造4种篡改场景，验证BlockLedger检测率 = 100%：
  Attack 1: 修改第3块内容（篡改历史收据 payload_hashes）
  Attack 2: 删除第2块（删除区块）
  Attack 3: 重放攻击（复制第1块追加到链尾）
  Attack 4: 重排序（交换第1块与第2块的位置）

同时验证合法链通过校验，并输出安全测试报告至
  out/verification/blockchain_security.md
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

# 确保项目根目录在 sys.path
_project_root = str(Path(__file__).parent.parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

from carbon_trust.trust.ledger.block_ledger import BlockLedger, compute_block_hash
from carbon_trust.trust.merkle import build_merkle_root, hash_leaf


# ── 工具函数 ─────────────────────────────────────────────────────────────────

def _make_hashes(*names: str) -> list[str]:
    return [hashlib.sha256(n.encode()).hexdigest() for n in names]


def _read_jsonl(path: str) -> list[dict]:
    with open(path, "r") as f:
        return [json.loads(line.strip()) for line in f if line.strip()]


def _write_jsonl(path: str, blocks: list[dict]) -> None:
    with open(path, "w") as f:
        for b in blocks:
            f.write(json.dumps(b, ensure_ascii=False) + "\n")


def _clone_ledger(src: str, tmpdir: str, name: str) -> str:
    """从 src 复制一份新的账本文件，返回新路径。"""
    dst = os.path.join(tmpdir, f"{name}.jsonl")
    shutil.copy2(src, dst)
    return dst


# ── 合法账本构建（5块：1创世+4业务） ────────────────────────────────────────

def build_legitimate_ledger(path: str) -> BlockLedger:
    """创建包含5个块（含创世块）的合法账本。"""
    ledger = BlockLedger(path)
    # 块1：EV充电会话记录
    ledger.append_block(
        _make_hashes("session_001", "session_002"),
        timestamp="2026-06-01T08:00:00+00:00",
    )
    # 块2：碳信用核算收据
    ledger.append_block(
        _make_hashes("receipt_A1", "receipt_A2", "receipt_A3"),
        timestamp="2026-06-01T12:00:00+00:00",
    )
    # 块3：VPP调度记录
    ledger.append_block(
        _make_hashes("vpp_dispatch_x", "vpp_dispatch_y"),
        timestamp="2026-06-01T18:00:00+00:00",
    )
    # 块4：碳积分兑换记录
    ledger.append_block(
        _make_hashes("redemption_001"),
        timestamp="2026-06-01T23:00:00+00:00",
    )
    return ledger


# ── 攻击场景（各自在独立副本上操作） ────────────────────────────────────────

def attack_1_modify_block_content(ledger_path: str, tmpdir: str) -> dict:
    """Attack 1: 修改第3块（index=3, VPP调度）的 payload_hashes。

    模拟攻击者篡改历史碳核算收据内容，同时重新计算 merkle_root 和 block_hash
    以覆盖第3块的自洽校验——但因下游第4块的 prev_hash 引用的仍是原始 block_hash，
    链路在第4块处断裂。
    """
    path = _clone_ledger(ledger_path, tmpdir, "attack1")
    blocks = _read_jsonl(path)

    # 篡改 index=3 的 payload_hashes
    blocks[3]["payload_hashes"] = _make_hashes("evil_dispatch_x", "evil_dispatch_y")
    new_root = build_merkle_root(blocks[3]["payload_hashes"])
    blocks[3]["merkle_root"] = new_root
    blocks[3]["block_hash"] = compute_block_hash(
        blocks[3]["index"], blocks[3]["prev_hash"],
        new_root, blocks[3]["timestamp"],
        blocks[3]["payload_hashes"],
    )
    # 下游第4块 prev_hash 仍引用原始 block_hash → 链断

    _write_jsonl(path, blocks)
    result = BlockLedger(path).verify_chain()
    return {
        "name": "Attack 1: Modify block 3 payload",
        "description": "篡改第3块（VPP调度）payload_hashes，重算该块 merkle_root/block_hash，下游链路断裂",
        "detected": not result["valid"],
        "broken_index": result.get("broken_index"),
        "reason": result.get("reason"),
    }


def attack_2_delete_block(ledger_path: str, tmpdir: str) -> dict:
    """Attack 2: 删除第2块（index=2，碳信用核算收据）。

    模拟攻击者删除区块掩盖碳信用记录。删除后第3块的 prev_hash
    不再等于第1块的 block_hash，链路立即断裂。
    """
    path = _clone_ledger(ledger_path, tmpdir, "attack2")
    blocks = _read_jsonl(path)
    filtered = [b for b in blocks if b["index"] != 2]
    _write_jsonl(path, filtered)

    result = BlockLedger(path).verify_chain()
    return {
        "name": "Attack 2: Delete block 2",
        "description": "删除第2块（碳信用核算收据），第3块 prev_hash 链路断裂",
        "detected": not result["valid"],
        "broken_index": result.get("broken_index"),
        "reason": result.get("reason"),
    }


def attack_3_replay_block(ledger_path: str, tmpdir: str) -> dict:
    """Attack 3: 重放攻击——将第1块（index=1）原样复制并追加到链尾。

    追加后链尾出现两个相邻块具有相同 block_hash 且 prev_hash 冲突，
    verify_chain 在重放块处检测到 prev_hash 链接断裂。
    """
    path = _clone_ledger(ledger_path, tmpdir, "attack3")
    blocks = _read_jsonl(path)

    replayed = copy.deepcopy(next(b for b in blocks if b["index"] == 1))
    with open(path, "a") as f:
        f.write(json.dumps(replayed, ensure_ascii=False) + "\n")

    result = BlockLedger(path).verify_chain()
    return {
        "name": "Attack 3: Replay block 1 (append duplicate)",
        "description": "将第1块原样复制追加到链尾，重放块 prev_hash 与前块 block_hash 不匹配",
        "detected": not result["valid"],
        "broken_index": result.get("broken_index"),
        "reason": result.get("reason"),
    }


def attack_4_reorder_blocks(ledger_path: str, tmpdir: str) -> dict:
    """Attack 4: 重排序——交换第1块和第2块在 JSONL 文件中的位置。

    交换后第1块（原位置2）的 prev_hash 引用的是创世块之前，
    与 verify_chain 期望的前块 block_hash 不符，在第1块处检测到断裂。
    """
    path = _clone_ledger(ledger_path, tmpdir, "attack4")
    blocks = _read_jsonl(path)

    # 交换 positions 1 和 2（即 index=1 和 index=2 的块）
    reordered = []
    for b in blocks:
        if b["index"] == 1:
            reordered.append(next(x for x in blocks if x["index"] == 2))
        elif b["index"] == 2:
            reordered.append(next(x for x in blocks if x["index"] == 1))
        else:
            reordered.append(b)
    _write_jsonl(path, reordered)

    result = BlockLedger(path).verify_chain()
    return {
        "name": "Attack 4: Reorder blocks (swap block 1 and 2)",
        "description": "交换第1块与第2块位置，首个被换块的 prev_hash 与期望值不匹配",
        "detected": not result["valid"],
        "broken_index": result.get("broken_index"),
        "reason": result.get("reason"),
    }


# ── 报告生成 ─────────────────────────────────────────────────────────────────

def generate_report(
    legitimate_result: dict,
    attacks: list[dict],
    detection_rate: float,
    run_at: str,
    output_path: str,
) -> None:
    threshold_met = detection_rate == 1.0 and legitimate_result["valid"]
    overall = "PASS" if threshold_met else "FAIL"

    lines: list[str] = []
    lines.append("# 区块链存证安全测试报告")
    lines.append("")
    lines.append(f"**测试时间**: {run_at}")
    lines.append(f"**验证任务**: V1-5 — 区块链存证完整性")
    lines.append(f"**总体结论**: {'✅ PASS' if threshold_met else '❌ FAIL'}")
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("## 测试概述")
    lines.append("")
    lines.append("| 指标 | 结果 |")
    lines.append("|------|------|")
    lines.append(f"| 合法链验证 | {'✅ PASS' if legitimate_result['valid'] else '❌ FAIL'} |")
    lines.append(
        f"| 篡改检测率 | "
        f"{'✅ 100%' if detection_rate == 1.0 else f'❌ {detection_rate*100:.0f}%'} |"
    )
    lines.append(f"| 测试攻击总数 | {len(attacks)} |")
    lines.append(f"| 成功检测次数 | {sum(1 for a in attacks if a['detected'])} |")
    lines.append(f"| DoD 阈值满足 | {'✅ 是' if threshold_met else '❌ 否'} |")
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("## 合法链验证")
    lines.append("")
    lines.append(
        "创建包含5个块的合法账本（1个创世块 + 4个业务块），验证完整链通过 `verify_chain()`。"
    )
    lines.append("")
    lines.append(f"- **结果**: {'✅ PASS — 链完整，所有校验通过' if legitimate_result['valid'] else '❌ FAIL — 合法链校验异常'}")
    lines.append(f"- **broken_index**: `{legitimate_result.get('broken_index')}`")
    lines.append(f"- **reason**: `{legitimate_result.get('reason')}`")
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("## 攻击场景详情")
    lines.append("")

    for atk in attacks:
        detected_str = "✅ 已检测" if atk["detected"] else "❌ 未检测（漏报！）"
        lines.append(f"### {atk['name']}")
        lines.append("")
        lines.append(f"**描述**: {atk['description']}")
        lines.append("")
        lines.append("| 项目 | 值 |")
        lines.append("|------|-----|")
        lines.append(f"| 检测结果 | {detected_str} |")
        lines.append(f"| 断裂块索引 | `{atk['broken_index']}` |")
        lines.append(f"| 检测原因 | {atk['reason']} |")
        lines.append("")

    lines.append("---")
    lines.append("")
    lines.append("## 防篡改机制说明")
    lines.append("")
    lines.append("BlockLedger 的防篡改能力由三层校验组成：")
    lines.append("")
    lines.append("### 1. Merkle Root 一致性校验")
    lines.append(
        "每块存储 `merkle_root`；验证时重新由 `payload_hashes` 计算并比对。"
        "任何 payload 内容修改 → `merkle_root` 不匹配 → **立即检测**。"
    )
    lines.append("")
    lines.append("### 2. block_hash 自洽校验")
    lines.append(
        "`block_hash` 覆盖 `(index, prev_hash, merkle_root, timestamp, payload_hashes)` 全部字段。"
        "任意字段修改 → `block_hash` 不匹配 → **立即检测**。"
    )
    lines.append("")
    lines.append("### 3. prev_hash 链接校验")
    lines.append(
        "每块 `prev_hash` 必须等于前块 `block_hash`。"
        "删除/重排/重放块都会破坏此链接 → **立即检测**。"
    )
    lines.append("")
    lines.append("| 攻击类型 | 触发的校验层 |")
    lines.append("|---------|------------|")
    lines.append("| 修改块内容（Attack 1）| prev_hash 链接（下游块） |")
    lines.append("| 删除区块（Attack 2）| prev_hash 链接 |")
    lines.append("| 重放攻击（Attack 3）| prev_hash 链接 |")
    lines.append("| 重排序（Attack 4）| prev_hash 链接 |")
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("## 结论")
    lines.append("")
    if threshold_met:
        lines.append("**DoD 完全满足**：")
        lines.append(f"- ✅ 篡改检测率 = 100%（{len(attacks)}/{len(attacks)} 攻击场景全部检测）")
        lines.append("- ✅ 合法链通过验证（不产生误报）")
        lines.append("- ✅ BlockLedger 三层防篡改机制有效抵御内容篡改、区块删除、重放攻击和重排序攻击")
    else:
        lines.append("**DoD 未满足** — 请检查未检测到的攻击场景。")
        for atk in attacks:
            if not atk["detected"]:
                lines.append(f"- ❌ 未检测: {atk['name']}")

    with open(output_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


# ── 主流程 ────────────────────────────────────────────────────────────────────

def main() -> dict:
    run_at = datetime.now(tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # 输出目录
    report_dir = Path(__file__).parent.parent / "out" / "verification"
    report_dir.mkdir(parents=True, exist_ok=True)
    report_path = str(report_dir / "blockchain_security.md")

    print("=" * 60)
    print("V1-5: 区块链存证完整性安全验证")
    print("=" * 60)

    with tempfile.TemporaryDirectory(prefix="v1_5_blockchain_") as tmpdir:
        # 1. 构建合法账本（5块）
        ledger_path = os.path.join(tmpdir, "ledger.jsonl")
        ledger = build_legitimate_ledger(ledger_path)
        blocks = ledger.read_all()
        assert len(blocks) == 5, f"预期5个块，实际 {len(blocks)} 个"
        print(f"\n[合法账本] 已创建 {len(blocks)} 个块")

        # 2. 验证合法链
        legitimate_result = ledger.verify_chain()
        print(f"[合法链]  valid={legitimate_result['valid']}, reason={legitimate_result['reason']}")

        # 3. 执行4种攻击（每次在独立副本上操作）
        print("\n[攻击测试]")
        attacks = [
            attack_1_modify_block_content(ledger_path, tmpdir),
            attack_2_delete_block(ledger_path, tmpdir),
            attack_3_replay_block(ledger_path, tmpdir),
            attack_4_reorder_blocks(ledger_path, tmpdir),
        ]

        for atk in attacks:
            status = "DETECTED" if atk["detected"] else "MISSED"
            print(
                f"  [{status:8s}] {atk['name']}"
                f" | broken_index={atk['broken_index']}"
                f" | {atk['reason']}"
            )

        # 4. 统计检测率
        detected_count = sum(1 for a in attacks if a["detected"])
        detection_rate = detected_count / len(attacks)

        print(f"\n检测率: {detected_count}/{len(attacks)} = {detection_rate * 100:.0f}%")
        print(f"合法链: {'PASS' if legitimate_result['valid'] else 'FAIL'}")

        # 5. 生成报告
        generate_report(
            legitimate_result=legitimate_result,
            attacks=attacks,
            detection_rate=detection_rate,
            run_at=run_at,
            output_path=report_path,
        )
        print(f"\n报告已写入: {report_path}")

        # 6. 返回结果
        threshold_met = detection_rate == 1.0 and legitimate_result["valid"]
        result = {
            "task": "V1-5",
            "status": "PASS" if threshold_met else "FAIL",
            "detection_rate": detection_rate,
            "attacks_tested": len(attacks),
            "legitimate_pass": legitimate_result["valid"],
            "threshold_met": threshold_met,
            "report_path": report_path,
        }

    print("\nFINAL:")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return result


if __name__ == "__main__":
    main()
