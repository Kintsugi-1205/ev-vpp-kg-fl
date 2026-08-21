"""V2-6 验证脚本：6类用户分群准确性验证

使用合成数据（每类20个用户，共120个）验证 UserSegmenter 分群算法，
对比 ground truth，计算准确率并输出混淆矩阵。

目标：准确率 >= 85%
输出：out/verification/clustering_accuracy.md
"""

from __future__ import annotations

import sys
from pathlib import Path

# 确保 project root 在 sys.path
project_root = Path(__file__).resolve().parent.parent
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

from ev_charging.recsys.profile import BaseProfile
from ev_charging.recsys.segmenter import UserSegment, UserSegmenter

SEGMENT_NAMES = [
    UserSegment.TECH_SAVVY.value,
    UserSegment.PASSIVE.value,
    UserSegment.CARBON_CONSCIOUS.value,
    UserSegment.COST_SENSITIVE.value,
    UserSegment.TIME_URGENT.value,
    UserSegment.BALANCED.value,
]

N_PER_CLASS = 20  # 每类合成用户数


def make_profile(
    user_id: str,
    *,
    carbon: float = 0.5,
    cost: float = 0.5,
    time_s: float = 0.5,
    tech: float = 0.5,
    weights: dict | None = None,
    interaction_count: int = 50,
) -> BaseProfile:
    """构造可控的 BaseProfile."""
    dynamic = {
        "carbon_sensitivity": carbon,
        "cost_sensitivity": cost,
        "time_sensitivity": time_s,
        "tech_familiarity": tech,
    }
    if weights is None:
        weights = {"carbon": carbon, "cost": cost, "time": time_s}
    return BaseProfile(
        user_id=user_id,
        dynamic_features=dynamic,
        preference_weights=weights,
        metadata={"interaction_count": interaction_count},
    )


def generate_synthetic_users() -> list[tuple[BaseProfile, str]]:
    """生成120个合成用户，每类20个，附带 ground-truth 标签.

    设计原则：
    - TECH_SAVVY: tech_familiarity > 0.7（最高优先级）
    - PASSIVE: interaction_count < 5 且 carbon/cost/time 均 < 0.4
    - CARBON_CONSCIOUS: carbon dominant（最大权重）且 carbon_sensitivity >= 0.7，tech <= 0.6
    - COST_SENSITIVE: cost dominant 且 cost_sensitivity >= 0.7，tech <= 0.6
    - TIME_URGENT: time dominant 且 time_sensitivity >= 0.7，tech <= 0.6
    - BALANCED: 无主导（最大敏感度 < 0.7），tech <= 0.6，interaction >= 5
    """
    users: list[tuple[BaseProfile, str]] = []
    idx = 0

    # ---- TECH_SAVVY (20 users) ----
    # tech_familiarity > 0.7，覆盖不同的其他特征组合
    for i in range(N_PER_CLASS):
        tech_val = 0.75 + (i % 5) * 0.04  # 0.75 ~ 0.91
        carbon_val = 0.3 + (i % 4) * 0.15  # vary to ensure no other rule interferes
        cost_val = 0.2 + (i % 3) * 0.1
        time_val = 0.1 + (i % 4) * 0.1
        interaction = 10 + i * 2
        users.append((
            make_profile(
                f"u{idx:03d}",
                carbon=carbon_val,
                cost=cost_val,
                time_s=time_val,
                tech=tech_val,
                interaction_count=interaction,
            ),
            UserSegment.TECH_SAVVY.value,
        ))
        idx += 1

    # ---- PASSIVE (20 users) ----
    # interaction_count < 5 AND all sensitivities < 0.4
    for i in range(N_PER_CLASS):
        carbon_val = 0.05 + (i % 7) * 0.04  # 0.05 ~ 0.29, all < 0.4
        cost_val = 0.05 + ((i + 1) % 7) * 0.04
        time_val = 0.05 + ((i + 2) % 7) * 0.04
        tech_val = 0.1 + (i % 5) * 0.05  # tech <= 0.3, not > 0.7
        interaction = 1 + (i % 4)  # 1..4, all < 5
        users.append((
            make_profile(
                f"u{idx:03d}",
                carbon=carbon_val,
                cost=cost_val,
                time_s=time_val,
                tech=tech_val,
                interaction_count=interaction,
            ),
            UserSegment.PASSIVE.value,
        ))
        idx += 1

    # ---- CARBON_CONSCIOUS (20 users) ----
    # tech <= 0.6, interaction >= 5
    # carbon dominant (highest weight) AND carbon_sensitivity >= 0.7
    for i in range(N_PER_CLASS):
        carbon_val = 0.70 + (i % 5) * 0.04  # 0.70..0.86, >= 0.7
        cost_val = 0.1 + (i % 4) * 0.05  # much lower, so carbon is dominant
        time_val = 0.05 + (i % 3) * 0.05
        tech_val = 0.2 + (i % 4) * 0.1  # <= 0.5, not > 0.7
        interaction = 10 + i
        users.append((
            make_profile(
                f"u{idx:03d}",
                carbon=carbon_val,
                cost=cost_val,
                time_s=time_val,
                tech=tech_val,
                interaction_count=interaction,
            ),
            UserSegment.CARBON_CONSCIOUS.value,
        ))
        idx += 1

    # ---- COST_SENSITIVE (20 users) ----
    # tech <= 0.6, interaction >= 5
    # cost dominant AND cost_sensitivity >= 0.7
    for i in range(N_PER_CLASS):
        cost_val = 0.70 + (i % 5) * 0.04  # 0.70..0.86
        carbon_val = 0.1 + (i % 4) * 0.05
        time_val = 0.05 + (i % 3) * 0.05
        tech_val = 0.2 + (i % 4) * 0.1  # <= 0.5
        interaction = 10 + i
        users.append((
            make_profile(
                f"u{idx:03d}",
                carbon=carbon_val,
                cost=cost_val,
                time_s=time_val,
                tech=tech_val,
                interaction_count=interaction,
            ),
            UserSegment.COST_SENSITIVE.value,
        ))
        idx += 1

    # ---- TIME_URGENT (20 users) ----
    # tech <= 0.6, interaction >= 5
    # time dominant AND time_sensitivity >= 0.7
    for i in range(N_PER_CLASS):
        time_val = 0.70 + (i % 5) * 0.04  # 0.70..0.86
        carbon_val = 0.1 + (i % 4) * 0.05
        cost_val = 0.05 + (i % 3) * 0.05
        tech_val = 0.2 + (i % 4) * 0.1  # <= 0.5
        interaction = 10 + i
        users.append((
            make_profile(
                f"u{idx:03d}",
                carbon=carbon_val,
                cost=cost_val,
                time_s=time_val,
                tech=tech_val,
                interaction_count=interaction,
            ),
            UserSegment.TIME_URGENT.value,
        ))
        idx += 1

    # ---- BALANCED (20 users) ----
    # tech <= 0.6, interaction >= 5
    # No dominant dimension (all sensitivities < 0.7)
    # Weights spread roughly evenly so no single dim "wins" above 0.7 threshold
    for i in range(N_PER_CLASS):
        # All sensitivities below 0.7 but above passive threshold (>= 0.4 for at least one)
        carbon_val = 0.40 + (i % 5) * 0.05  # 0.40..0.60
        cost_val = 0.40 + ((i + 2) % 5) * 0.05
        time_val = 0.40 + ((i + 4) % 5) * 0.05
        tech_val = 0.2 + (i % 4) * 0.1  # <= 0.5
        interaction = 15 + i
        users.append((
            make_profile(
                f"u{idx:03d}",
                carbon=carbon_val,
                cost=cost_val,
                time_s=time_val,
                tech=tech_val,
                interaction_count=interaction,
            ),
            UserSegment.BALANCED.value,
        ))
        idx += 1

    return users


def run_verification() -> dict:
    """执行验证，返回结果字典."""
    segmenter = UserSegmenter()
    users_with_labels = generate_synthetic_users()

    total = len(users_with_labels)
    correct = 0

    # 混淆矩阵: confusion[true_label][pred_label] = count
    confusion: dict[str, dict[str, int]] = {
        seg: {s: 0 for s in SEGMENT_NAMES} for seg in SEGMENT_NAMES
    }

    misclassifications: list[dict] = []

    for profile, true_label in users_with_labels:
        pred_label = segmenter.segment(profile)
        confusion[true_label][pred_label] += 1
        if pred_label == true_label:
            correct += 1
        else:
            misclassifications.append({
                "user_id": profile.user_id,
                "true": true_label,
                "pred": pred_label,
                "tech": profile.dynamic_features["tech_familiarity"],
                "carbon": profile.dynamic_features["carbon_sensitivity"],
                "cost": profile.dynamic_features["cost_sensitivity"],
                "time": profile.dynamic_features["time_sensitivity"],
                "interaction_count": profile.metadata["interaction_count"],
                "weights": profile.preference_weights,
            })

    accuracy = correct / total

    # Per-class metrics
    per_class: dict[str, dict] = {}
    for seg in SEGMENT_NAMES:
        tp = confusion[seg][seg]
        row_total = sum(confusion[seg].values())
        col_total = sum(confusion[s][seg] for s in SEGMENT_NAMES)
        precision = tp / col_total if col_total > 0 else 0.0
        recall = tp / row_total if row_total > 0 else 0.0
        f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
        per_class[seg] = {
            "tp": tp,
            "total_true": row_total,
            "precision": precision,
            "recall": recall,
            "f1": f1,
        }

    return {
        "total": total,
        "correct": correct,
        "accuracy": accuracy,
        "confusion": confusion,
        "per_class": per_class,
        "misclassifications": misclassifications,
    }


def format_confusion_matrix(confusion: dict) -> str:
    """将混淆矩阵格式化为 Markdown 表格."""
    # Column headers
    short = {
        "tech_savvy": "TECH",
        "passive": "PASS",
        "carbon_conscious": "CARB",
        "cost_sensitive": "COST",
        "time_urgent": "TIME",
        "balanced": "BALA",
    }

    header = "| True \\ Pred | " + " | ".join(short[s] for s in SEGMENT_NAMES) + " | Total |"
    separator = "|" + "---|" * (len(SEGMENT_NAMES) + 2)

    rows = [header, separator]
    for true_seg in SEGMENT_NAMES:
        row_counts = [confusion[true_seg][pred_seg] for pred_seg in SEGMENT_NAMES]
        row_total = sum(row_counts)
        row_str = f"| **{short[true_seg]}** | " + " | ".join(str(c) for c in row_counts) + f" | {row_total} |"
        rows.append(row_str)

    # Column totals
    col_totals = [sum(confusion[t][p] for t in SEGMENT_NAMES) for p in SEGMENT_NAMES]
    grand_total = sum(col_totals)
    total_row = "| **Total** | " + " | ".join(str(c) for c in col_totals) + f" | {grand_total} |"
    rows.append(total_row)

    return "\n".join(rows)


def write_report(result: dict, output_path: Path) -> None:
    """写 Markdown 报告."""
    accuracy = result["accuracy"]
    threshold_met = accuracy >= 0.85
    status = "PASS" if threshold_met else "FAIL"

    lines = [
        "# 验证报告：6类用户分群准确性 (V2-6)",
        "",
        "## 概要",
        "",
        f"| 项目 | 值 |",
        f"|------|-----|",
        f"| 总样本数 | {result['total']} |",
        f"| 正确分类 | {result['correct']} |",
        f"| 分类准确率 | **{accuracy:.2%}** |",
        f"| 达标阈值 (≥ 85%) | {'✅ 是' if threshold_met else '❌ 否'} |",
        f"| 验证状态 | **{status}** |",
        "",
        "## 分群算法说明",
        "",
        "采用 `ev_charging/recsys/segmenter.py` 中的 `UserSegmenter` 表驱动分群器，",
        "6类用户分群按优先级短路判定：",
        "",
        "| 优先级 | 分群类型 | 判定条件 |",
        "|--------|----------|---------|",
        "| 1 (最高) | TECH_SAVVY | `tech_familiarity > 0.7` |",
        "| 2 | PASSIVE | `interaction_count < 5` 且 `carbon/cost/time` 均 `< 0.4` |",
        "| 3 | CARBON_CONSCIOUS | carbon 权重最大 且 `carbon_sensitivity >= 0.7` |",
        "| 3 | COST_SENSITIVE | cost 权重最大 且 `cost_sensitivity >= 0.7` |",
        "| 3 | TIME_URGENT | time 权重最大 且 `time_sensitivity >= 0.7` |",
        "| 4 (兜底) | BALANCED | 以上均不满足 |",
        "",
        "## 混淆矩阵",
        "",
        "> 列为预测标签，行为真实标签",
        "> 缩写: TECH=tech_savvy, PASS=passive, CARB=carbon_conscious, COST=cost_sensitive, TIME=time_urgent, BALA=balanced",
        "",
        format_confusion_matrix(result["confusion"]),
        "",
        "## 逐类指标",
        "",
        "| 分群 | TP | 样本数 | Precision | Recall | F1 |",
        "|------|-----|--------|-----------|--------|-----|",
    ]

    for seg in SEGMENT_NAMES:
        m = result["per_class"][seg]
        lines.append(
            f"| {seg} | {m['tp']} | {m['total_true']} | "
            f"{m['precision']:.3f} | {m['recall']:.3f} | {m['f1']:.3f} |"
        )

    lines += [
        "",
        "## 合成数据设计",
        "",
        f"- 每类合成用户数：{N_PER_CLASS}",
        f"- 总用户数：{result['total']}",
        "- 每类特征均按照分群判定条件的内部区间构造，确保 ground-truth 标签确定。",
        "- 特征值在有效范围内变化，以测试算法对连续特征值的鲁棒性。",
        "",
    ]

    if result["misclassifications"]:
        lines += [
            "## 误分类案例",
            "",
            f"共 {len(result['misclassifications'])} 个误分类：",
            "",
            "| user_id | 真实标签 | 预测标签 | tech | carbon | cost | time | 交互数 |",
            "|---------|----------|---------|------|--------|------|------|--------|",
        ]
        for mc in result["misclassifications"][:20]:  # 最多显示20条
            lines.append(
                f"| {mc['user_id']} | {mc['true']} | {mc['pred']} | "
                f"{mc['tech']:.2f} | {mc['carbon']:.2f} | {mc['cost']:.2f} | "
                f"{mc['time']:.2f} | {mc['interaction_count']} |"
            )
        if len(result["misclassifications"]) > 20:
            lines.append(f"| ... | (省略 {len(result['misclassifications']) - 20} 条) | | | | | | |")
    else:
        lines += [
            "## 误分类案例",
            "",
            "无误分类，全部样本分类正确。",
            "",
        ]

    lines += [
        "## 结论",
        "",
        f"分群算法在合成数据集上的准确率为 **{accuracy:.2%}**，",
        f"{'达到' if threshold_met else '未达到'} 85% 的验收阈值。",
        f"验证状态：**{status}**",
    ]

    output_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"报告已写入: {output_path}")


def main() -> None:
    result = run_verification()
    accuracy = result["accuracy"]
    threshold_met = accuracy >= 0.85
    status = "PASS" if threshold_met else "FAIL"

    print(f"总样本数: {result['total']}")
    print(f"正确分类: {result['correct']}")
    print(f"准确率: {accuracy:.2%}")
    print(f"达标 (>=85%): {threshold_met}")
    print(f"状态: {status}")

    if result["misclassifications"]:
        print(f"\n误分类 ({len(result['misclassifications'])} 个):")
        for mc in result["misclassifications"][:5]:
            print(f"  {mc['user_id']}: true={mc['true']}, pred={mc['pred']}, "
                  f"tech={mc['tech']:.2f}, carbon={mc['carbon']:.2f}, "
                  f"cost={mc['cost']:.2f}, time={mc['time']:.2f}, "
                  f"interaction={mc['interaction_count']}")

    output_path = project_root / "out" / "verification" / "clustering_accuracy.md"
    write_report(result, output_path)

    import json
    summary = {
        "task": "V2-6",
        "status": status,
        "accuracy": round(accuracy, 4),
        "threshold_met": threshold_met,
        "report_path": "out/verification/clustering_accuracy.md",
    }
    print("\nJSON Summary:")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
