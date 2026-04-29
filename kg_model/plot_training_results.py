"""Plot loss curves and evaluation metrics for all EV-VPP model routes."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np


PROJECT_ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = PROJECT_ROOT / "output_viz" / "kg_model"

MODEL_FILES = {
    "Tabular Baseline": "tabular_baseline_metrics.json",
    "Global KG": "centralized_kg_metrics.json",
    "Federated KG": "federated_kg_metrics.json",
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Plot KG model training results.")
    parser.add_argument("--split", choices=["val", "test"], default="test")
    return parser.parse_args()


def load_metrics() -> dict[str, dict]:
    metrics = {}
    missing = []
    for model_name, filename in MODEL_FILES.items():
        path = OUTPUT_DIR / filename
        if not path.exists():
            missing.append(str(path))
            continue
        metrics[model_name] = json.loads(path.read_text(encoding="utf-8"))
    if missing:
        raise FileNotFoundError("Missing metrics files:\n" + "\n".join(missing))
    return metrics


def plot_loss_curves(metrics: dict[str, dict]) -> Path:
    plt.figure(figsize=(12, 7))
    for model_name, payload in metrics.items():
        history = payload.get("history", [])
        if not history:
            continue
        x = [row.get("epoch", row.get("round")) for row in history]
        train_loss = [row.get("train_loss") for row in history]
        val_loss = [row.get("val_loss") for row in history]
        plt.plot(x, train_loss, marker="o", linewidth=1.8, label=f"{model_name} train")
        plt.plot(x, val_loss, marker="s", linewidth=1.8, linestyle="--", label=f"{model_name} val")

    plt.title("EV-VPP Model Training Loss")
    plt.xlabel("Epoch / Federated Round")
    plt.ylabel("Multi-task loss")
    plt.grid(alpha=0.22)
    plt.legend(fontsize=9)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    output_path = OUTPUT_DIR / "model_loss_curves.png"
    plt.tight_layout()
    plt.savefig(output_path, dpi=220)
    plt.close()
    return output_path


def plot_metric_group(
    metrics: dict[str, dict],
    split: str,
    metric_names: list[str],
    title: str,
    output_name: str,
) -> Path:
    model_names = list(metrics.keys())
    x = np.arange(len(metric_names))
    width = 0.24

    plt.figure(figsize=(12, 7))
    for idx, model_name in enumerate(model_names):
        values = [_metric_value(metrics[model_name][split].get(metric)) for metric in metric_names]
        plt.bar(x + (idx - 1) * width, values, width=width, label=model_name)

    plt.xticks(x, metric_names, rotation=20, ha="right")
    plt.title(title)
    plt.ylabel("Metric value")
    plt.grid(axis="y", alpha=0.22)
    plt.legend()
    output_path = OUTPUT_DIR / output_name
    plt.tight_layout()
    plt.savefig(output_path, dpi=220)
    plt.close()
    return output_path


def _metric_value(value) -> float:
    if value is None:
        return 0.0
    return float(value)


def save_summary_table(metrics: dict[str, dict], split: str) -> Path:
    selected = [
        "accuracy",
        "precision",
        "recall",
        "f1",
        "roc_auc",
        "pr_auc",
        "dispatchable_f1",
        "margin_mae",
        "margin_rmse",
        "margin_r2",
        "false_dispatch_rate",
        "aggregate_margin_error",
    ]
    lines = ["model," + ",".join(selected)]
    for model_name, payload in metrics.items():
        row = [model_name]
        for metric in selected:
            value = payload[split].get(metric)
            row.append("" if value is None else f"{float(value):.6f}")
        lines.append(",".join(row))

    output_path = OUTPUT_DIR / f"model_{split}_metrics_summary.csv"
    output_path.write_text("\n".join(lines), encoding="utf-8")
    return output_path


def main() -> None:
    args = parse_args()
    metrics = load_metrics()
    paths = [
        plot_loss_curves(metrics),
        plot_metric_group(
            metrics,
            args.split,
            ["accuracy", "precision", "recall", "f1", "roc_auc", "pr_auc"],
            f"EV-VPP Flexible Label Classification Metrics ({args.split})",
            f"model_{args.split}_classification_metrics.png",
        ),
        plot_metric_group(
            metrics,
            args.split,
            ["margin_mae", "margin_rmse", "margin_r2"],
            f"EV-VPP Flex Margin Regression Metrics ({args.split})",
            f"model_{args.split}_regression_metrics.png",
        ),
        plot_metric_group(
            metrics,
            args.split,
            ["dispatchable_identification_rate", "false_dispatch_rate", "aggregate_margin_error"],
            f"EV-VPP Dispatch Business Metrics ({args.split})",
            f"model_{args.split}_business_metrics.png",
        ),
        save_summary_table(metrics, args.split),
    ]
    for path in paths:
        print(f"[plot] wrote {path}")


if __name__ == "__main__":
    main()
