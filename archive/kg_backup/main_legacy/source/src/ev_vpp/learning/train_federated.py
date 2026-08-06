"""Federated EV-VPP knowledge-graph learning entrypoint."""

from __future__ import annotations

import argparse

import torch
from torch.utils.data import DataLoader

from ev_vpp.learning.aggregation import client_weight, state_dict_weighted_average
from ev_vpp.learning.datasets import EpisodeKGDataset, load_kg_data, scenario_chronological_splits, scenario_client_indices
from ev_vpp.learning.models import EpisodeKGModel
from ev_vpp.learning.training import (
    class_pos_weight,
    evaluate,
    evaluate_loss,
    model_selection_score,
    save_json,
    train_one_epoch,
    tune_thresholds,
)
from ev_vpp.paths import MODEL_DIR, SCORE_DIR, ensure_runtime_dirs


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Train federated EV-VPP KG model.")
    parser.add_argument("--rounds", type=int, default=20)
    parser.add_argument("--local-epochs", type=int, default=3)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--lr", type=float, default=1e-3)
    parser.add_argument("--hidden-dim", type=int, default=64)
    parser.add_argument("--embedding-dim", type=int, default=8)
    parser.add_argument(
        "--aggregation",
        choices=["sample", "uniform", "positive"],
        default="positive",
        help="sample=FedAvg, uniform=client-equal, positive=sample + lambda * positives",
    )
    parser.add_argument("--positive-lambda", type=float, default=5.0)
    parser.add_argument("--use-pos-weight", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--focal-gamma", type=float, default=None)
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
    dispatch_recall = metrics["dispatchable_recall"]
    return round(0.35 * margin_quality + 0.2 * class_quality + 0.25 * dispatch_quality + 0.2 * dispatch_recall, 3)


def main() -> None:
    ensure_runtime_dirs()
    args = parse_args()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    bundle = load_kg_data()
    client_all_indices = scenario_client_indices(bundle.frame)
    client_train_indices, val_idx, test_idx = scenario_chronological_splits(bundle.frame)

    train_indices = [idx for indices in client_train_indices.values() for idx in indices]
    flex_pos_weight = class_pos_weight(bundle.flexible_label[train_indices]) if args.use_pos_weight else None
    dispatch_pos_weight = class_pos_weight(bundle.dispatchable_label[train_indices]) if args.use_pos_weight else None

    global_model = _new_model(bundle, args, device)
    val_loader = DataLoader(EpisodeKGDataset(bundle, val_idx), batch_size=args.batch_size)
    test_loader = DataLoader(EpisodeKGDataset(bundle, test_idx), batch_size=args.batch_size)
    history = []
    best_score = None
    best_round = 0
    best_state = None
    best_thresholds = {"threshold": 0.5, "dispatchable_threshold": 0.5}

    for round_idx in range(1, args.rounds + 1):
        weighted_states = []
        client_losses = {}
        client_weights = {}
        for client_name, indices in client_train_indices.items():
            local_model = _new_model(bundle, args, device)
            local_model.load_state_dict(global_model.state_dict())
            optimizer = torch.optim.Adam(local_model.parameters(), lr=args.lr)
            loader = DataLoader(EpisodeKGDataset(bundle, indices), batch_size=args.batch_size, shuffle=True)

            losses = []
            for _ in range(args.local_epochs):
                losses.append(
                    train_one_epoch(
                        local_model,
                        loader,
                        optimizer,
                        device,
                        flexible_pos_weight=flex_pos_weight,
                        dispatchable_pos_weight=dispatch_pos_weight,
                        focal_gamma=args.focal_gamma,
                    )
                )

            positives = int(bundle.dispatchable_label[indices].sum())
            weight = client_weight(
                strategy=args.aggregation,
                sample_count=len(indices),
                positive_count=positives,
                positive_lambda=args.positive_lambda,
            )
            weighted_states.append(
                ({key: value.detach().cpu().clone() for key, value in local_model.state_dict().items()}, weight)
            )
            client_losses[client_name] = float(sum(losses) / len(losses))
            client_weights[client_name] = float(weight)

        global_model.load_state_dict(state_dict_weighted_average(weighted_states))
        val_loss = evaluate_loss(
            global_model,
            val_loader,
            device,
            flexible_pos_weight=flex_pos_weight,
            dispatchable_pos_weight=dispatch_pos_weight,
            focal_gamma=args.focal_gamma,
        )
        thresholds = tune_thresholds(global_model, val_loader, device)
        val_metrics = evaluate(
            global_model,
            val_loader,
            device,
            flexible_threshold=thresholds["threshold"],
            dispatchable_threshold=thresholds["dispatchable_threshold"],
        )
        current_score = model_selection_score(val_metrics)
        history.append(
            {
                "round": round_idx,
                "train_loss": float(sum(client_losses.values()) / len(client_losses)),
                "val_loss": val_loss,
                "client_losses": client_losses,
                "client_weights": client_weights,
                **thresholds,
                **val_metrics,
            }
        )
        print(
            f"[federated] round={round_idx:03d} val_loss={val_loss:.4f} "
            f"dispatch_recall={val_metrics['dispatchable_recall']:.4f} "
            f"dispatch_f1={val_metrics['dispatchable_f1']:.4f} margin_mae={val_metrics['margin_mae']:.4f}"
        )
        if best_score is None or current_score > best_score:
            best_score = current_score
            best_round = round_idx
            best_thresholds = thresholds
            best_state = {key: value.detach().cpu().clone() for key, value in global_model.state_dict().items()}

    if best_state is not None:
        global_model.load_state_dict(best_state)

    test_metrics = evaluate(
        global_model,
        test_loader,
        device,
        flexible_threshold=best_thresholds["threshold"],
        dispatchable_threshold=best_thresholds["dispatchable_threshold"],
    )
    client_metrics = {}
    vpp_scores = {}
    for client_name, indices in client_all_indices.items():
        loader = DataLoader(EpisodeKGDataset(bundle, indices), batch_size=args.batch_size)
        metrics = evaluate(
            global_model,
            loader,
            device,
            flexible_threshold=best_thresholds["threshold"],
            dispatchable_threshold=best_thresholds["dispatchable_threshold"],
        )
        client_metrics[client_name] = metrics
        vpp_scores[f"VPP_{client_name}"] = _quality_from_metrics(metrics)

    payload = {
        "rounds": args.rounds,
        "local_epochs": args.local_epochs,
        "aggregation": args.aggregation,
        "positive_lambda": args.positive_lambda,
        "use_pos_weight": args.use_pos_weight,
        "flexible_pos_weight": flex_pos_weight,
        "dispatchable_pos_weight": dispatch_pos_weight,
        "focal_gamma": args.focal_gamma,
        "best_round": best_round,
        "best_thresholds": best_thresholds,
        "selection_primary": ["dispatchable_recall", "dispatchable_f1", "dispatchable_pr_auc", "-margin_mae"],
        "train_clients": {key: int(len(value)) for key, value in client_train_indices.items()},
        "val": evaluate(
            global_model,
            val_loader,
            device,
            flexible_threshold=best_thresholds["threshold"],
            dispatchable_threshold=best_thresholds["dispatchable_threshold"],
        ),
        "test": test_metrics,
        "clients": client_metrics,
        "history": history,
    }

    torch.save(global_model.state_dict(), MODEL_DIR / "federated_kg_model.pt")
    save_json(payload, MODEL_DIR / "federated_metrics.json")
    save_json(vpp_scores, SCORE_DIR / "vpp_scores.json")
    save_json(client_metrics, SCORE_DIR / "client_metrics.json")

    print(f"[federated] saved metrics to {MODEL_DIR / 'federated_metrics.json'}")


if __name__ == "__main__":
    main()
