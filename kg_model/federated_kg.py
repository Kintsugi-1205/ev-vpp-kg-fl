"""Federated EV-VPP knowledge-graph learning entrypoint."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import torch
from torch.utils.data import DataLoader

from kg_model.data import EpisodeKGDataset, load_kg_data, scenario_chronological_splits, scenario_client_indices
from kg_model.models import EpisodeKGModel
from kg_model.training import evaluate, evaluate_loss, save_json, state_dict_weighted_average, train_one_epoch


PROJECT_ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = PROJECT_ROOT / "output_viz" / "kg_model"
VPP_SCORE_PATH = PROJECT_ROOT / "data" / "vpp_scores.json"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Train federated EV-VPP KG model.")
    parser.add_argument("--rounds", type=int, default=20)
    parser.add_argument("--local-epochs", type=int, default=3)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--lr", type=float, default=1e-3)
    parser.add_argument("--hidden-dim", type=int, default=64)
    parser.add_argument("--embedding-dim", type=int, default=8)
    parser.add_argument("--write-vpp-scores", action="store_true")
    return parser.parse_args()


def _new_model(bundle, args, device):
    return EpisodeKGModel(
        numeric_dim=bundle.numeric_dim,
        relation_cardinalities=bundle.relation_cardinalities,
        embedding_dim=args.embedding_dim,
        hidden_dim=args.hidden_dim,
    ).to(device)


def _quality_from_metrics(metrics: dict[str, float]) -> float:
    margin_quality = max(0.0, 1.0 - metrics["margin_mae"])
    class_quality = metrics["f1"]
    dispatch_quality = metrics["dispatchable_f1"]
    return round(0.5 * margin_quality + 0.3 * class_quality + 0.2 * dispatch_quality, 3)


def main() -> None:
    args = parse_args()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    bundle = load_kg_data()
    client_all_indices = scenario_client_indices(bundle.frame)
    client_train_indices, val_idx, test_idx = scenario_chronological_splits(bundle.frame)

    global_model = _new_model(bundle, args, device)
    val_loader = DataLoader(EpisodeKGDataset(bundle, val_idx), batch_size=args.batch_size)
    test_loader = DataLoader(EpisodeKGDataset(bundle, test_idx), batch_size=args.batch_size)
    history = []
    best_val = float("inf")
    best_round = 0
    best_state = None

    for round_idx in range(1, args.rounds + 1):
        weighted_states = []
        client_losses = {}
        for client_name, indices in client_train_indices.items():
            local_model = _new_model(bundle, args, device)
            local_model.load_state_dict(global_model.state_dict())
            optimizer = torch.optim.Adam(local_model.parameters(), lr=args.lr)
            loader = DataLoader(EpisodeKGDataset(bundle, indices), batch_size=args.batch_size, shuffle=True)

            losses = []
            for _ in range(args.local_epochs):
                losses.append(train_one_epoch(local_model, loader, optimizer, device))
            weighted_states.append(
                ({key: value.detach().cpu().clone() for key, value in local_model.state_dict().items()}, len(indices))
            )
            client_losses[client_name] = float(sum(losses) / len(losses))

        global_state = state_dict_weighted_average(weighted_states)
        global_model.load_state_dict(global_state)
        val_loss = evaluate_loss(global_model, val_loader, device)
        val_metrics = evaluate(global_model, val_loader, device)
        history.append({"round": round_idx, "train_loss": float(sum(client_losses.values()) / len(client_losses)), "val_loss": val_loss, "client_losses": client_losses, **val_metrics})
        print(
            f"[federated] round={round_idx:03d} "
            f"val_loss={val_loss:.4f} val_margin_mae={val_metrics['margin_mae']:.4f} val_f1={val_metrics['f1']:.4f}"
        )
        if val_metrics["margin_mae"] < best_val:
            best_val = val_metrics["margin_mae"]
            best_round = round_idx
            best_state = {key: value.detach().cpu().clone() for key, value in global_model.state_dict().items()}

    if best_state is not None:
        global_model.load_state_dict(best_state)
    test_metrics = evaluate(global_model, test_loader, device)
    client_metrics = {}
    vpp_scores = {}
    for client_name, indices in client_all_indices.items():
        loader = DataLoader(EpisodeKGDataset(bundle, indices), batch_size=args.batch_size)
        metrics = evaluate(global_model, loader, device)
        client_metrics[client_name] = metrics
        vpp_scores[f"VPP_{client_name}"] = _quality_from_metrics(metrics)

    payload = {
        "rounds": args.rounds,
        "local_epochs": args.local_epochs,
        "best_round": best_round,
        "train_clients": {key: int(len(value)) for key, value in client_train_indices.items()},
        "val": evaluate(global_model, val_loader, device),
        "test": test_metrics,
        "clients": client_metrics,
        "history": history,
    }

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    torch.save(global_model.state_dict(), OUTPUT_DIR / "federated_kg_model.pt")
    save_json(payload, OUTPUT_DIR / "federated_kg_metrics.json")
    save_json(vpp_scores, OUTPUT_DIR / "federated_vpp_scores.json")

    if args.write_vpp_scores:
        VPP_SCORE_PATH.write_text(json.dumps(vpp_scores, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"[federated] saved metrics to {OUTPUT_DIR / 'federated_kg_metrics.json'}")


if __name__ == "__main__":
    main()
