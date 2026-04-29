"""Centralized EV-VPP knowledge-graph learning entrypoint."""

from __future__ import annotations

import argparse
from pathlib import Path

import torch
from torch.utils.data import DataLoader

import numpy as np

from kg_model.data import EpisodeKGDataset, load_kg_data, scenario_chronological_splits
from kg_model.models import EpisodeKGModel
from kg_model.training import evaluate, evaluate_loss, save_json, train_one_epoch


PROJECT_ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = PROJECT_ROOT / "output_viz" / "kg_model"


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

    best_val = float("inf")
    best_state = None
    stale_epochs = 0
    history = []

    for epoch in range(1, args.epochs + 1):
        train_loss = train_one_epoch(model, train_loader, optimizer, device)
        val_loss = evaluate_loss(model, val_loader, device)
        val_metrics = evaluate(model, val_loader, device)
        val_score = val_metrics["margin_mae"]
        history.append({"epoch": epoch, "train_loss": train_loss, "val_loss": val_loss, **val_metrics})
        print(
            f"[centralized] epoch={epoch:03d} "
            f"train_loss={train_loss:.4f} val_loss={val_loss:.4f} val_margin_mae={val_score:.4f}"
        )

        if val_score < best_val:
            best_val = val_score
            best_state = {key: value.detach().cpu().clone() for key, value in model.state_dict().items()}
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
        "val": evaluate(model, val_loader, device),
        "test": evaluate(model, test_loader, device),
        "history": history,
    }

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    torch.save(model.state_dict(), OUTPUT_DIR / "centralized_kg_model.pt")
    save_json(metrics, OUTPUT_DIR / "centralized_kg_metrics.json")
    print(f"[centralized] saved metrics to {OUTPUT_DIR / 'centralized_kg_metrics.json'}")


if __name__ == "__main__":
    main()
