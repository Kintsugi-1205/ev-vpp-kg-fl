"""Centralized EV-VPP knowledge-graph learning entrypoint."""

from __future__ import annotations

import argparse

import torch
from torch.utils.data import DataLoader

import numpy as np

from ev_vpp.learning.datasets import EpisodeKGDataset, load_kg_data, scenario_chronological_splits
from ev_vpp.learning.models import EpisodeKGModel
from ev_vpp.learning.training import evaluate, evaluate_loss, model_selection_score, save_json, train_one_epoch, tune_thresholds
from ev_vpp.paths import MODEL_DIR, ensure_runtime_dirs


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Train centralized EV-VPP KG model.")
    parser.add_argument("--epochs", type=int, default=80)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--lr", type=float, default=1e-3)
    parser.add_argument("--hidden-dim", type=int, default=64)
    parser.add_argument("--embedding-dim", type=int, default=8)
    parser.add_argument("--patience", type=int, default=15)
    return parser.parse_args()


def main() -> None:
    ensure_runtime_dirs()
    args = parse_args()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    bundle = load_kg_data()
    client_train_indices, val_idx, test_idx = scenario_chronological_splits(bundle.frame)
    train_idx = np.concatenate(list(client_train_indices.values()))

    train_loader = DataLoader(EpisodeKGDataset(bundle, train_idx), batch_size=args.batch_size, shuffle=True)
    val_loader = DataLoader(EpisodeKGDataset(bundle, val_idx), batch_size=args.batch_size)
    test_loader = DataLoader(EpisodeKGDataset(bundle, test_idx), batch_size=args.batch_size)

    model = EpisodeKGModel(
        numeric_dim=bundle.numeric_dim,
        relation_cardinalities=bundle.relation_cardinalities,
        embedding_dim=args.embedding_dim,
        hidden_dim=args.hidden_dim,
    ).to(device)
    optimizer = torch.optim.Adam(model.parameters(), lr=args.lr)

    best_score = None
    best_state = None
    best_thresholds = {"threshold": 0.5, "dispatchable_threshold": 0.5}
    stale_epochs = 0
    history = []

    for epoch in range(1, args.epochs + 1):
        train_loss = train_one_epoch(model, train_loader, optimizer, device)
        val_loss = evaluate_loss(model, val_loader, device)
        thresholds = tune_thresholds(model, val_loader, device)
        val_metrics = evaluate(
            model,
            val_loader,
            device,
            flexible_threshold=thresholds["threshold"],
            dispatchable_threshold=thresholds["dispatchable_threshold"],
        )
        val_score = model_selection_score(val_metrics)
        history.append({"epoch": epoch, "train_loss": train_loss, "val_loss": val_loss, **thresholds, **val_metrics})
        print(
            f"[centralized] epoch={epoch:03d} "
            f"train_loss={train_loss:.4f} val_loss={val_loss:.4f} "
            f"dispatch_recall={val_metrics['dispatchable_recall']:.4f} "
            f"margin_mae={val_metrics['margin_mae']:.4f}"
        )

        if best_score is None or val_score > best_score:
            best_score = val_score
            best_state = {key: value.detach().cpu().clone() for key, value in model.state_dict().items()}
            best_thresholds = thresholds
            stale_epochs = 0
        else:
            stale_epochs += 1
            if stale_epochs >= args.patience:
                break

    if best_state is not None:
        model.load_state_dict(best_state)

    metrics = {
        "train_size": int(len(train_idx)),
        "val_size": int(len(val_idx)),
        "test_size": int(len(test_idx)),
        "best_thresholds": best_thresholds,
        "selection_primary": ["dispatchable_recall", "dispatchable_f1", "dispatchable_pr_auc", "-margin_mae"],
        "val": evaluate(
            model,
            val_loader,
            device,
            flexible_threshold=best_thresholds["threshold"],
            dispatchable_threshold=best_thresholds["dispatchable_threshold"],
        ),
        "test": evaluate(
            model,
            test_loader,
            device,
            flexible_threshold=best_thresholds["threshold"],
            dispatchable_threshold=best_thresholds["dispatchable_threshold"],
        ),
        "history": history,
    }

    torch.save(model.state_dict(), MODEL_DIR / "centralized_kg_model.pt")
    save_json(metrics, MODEL_DIR / "centralized_kg_metrics.json")
    print(f"[centralized] saved metrics to {MODEL_DIR / 'centralized_kg_metrics.json'}")


if __name__ == "__main__":
    main()
