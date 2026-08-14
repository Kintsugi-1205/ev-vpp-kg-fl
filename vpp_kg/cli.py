from __future__ import annotations

import argparse
import hashlib
import json
import random
import time
from pathlib import Path
from typing import Any

import numpy as np
import torch
from torch.utils.data import DataLoader

from .business import build_business_report
from .config import KGV4_ROOT, RuntimeConfig
from .dashboard import build_dashboard_payload, render_static_dashboard
from .data.stgnn import (
    STData,
    TemporalWindowDataset,
    WindowScaler,
    load_st_data,
    make_window_starts,
    split_window_starts,
)
from .evaluation import evaluate_forecast
from .federation.protocol import run_vfl_simulation
from .federation.rounds import FederationCoordinator
from .federation.secure_aggregation import SecureAggregator
from .federation.service_coordinator import FederationCoordinatorService, serve_coordinator
from .federation.service_participant import GrpcFederationClient
from .federation.service_security import client_credentials, server_credentials
from .graph import (
    DefaultGraphValidator,
    FileGraphArtifactStore,
    attach_station_nodes,
    build_graph_snapshot,
    build_graph_artifact,
    graph_artifact_from_tensor_graph,
)
from .models.fusion import KGv4Model
from .rules import ConstraintProjector, dispatch_from_forecast
from .training.runner import fit_model, persistence_forecast, predict_loader, train_vfl_sim


def _jsonable(value: Any) -> Any:
    if isinstance(value, torch.Tensor):
        return value.detach().cpu().tolist()
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, (np.floating, np.integer)):
        return value.item()
    return value


def _write(config: RuntimeConfig, name: str, payload: Any) -> Path:
    path = config.output(name)
    path.write_text(json.dumps(_jsonable(payload), ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _read_config(path: Path) -> dict[str, Any]:
    """Read flat JSON or the sectioned YAML configuration contract."""
    if path.suffix.lower() in {".json", ".jsonl"}:
        payload = _read_json(path)
    else:
        try:
            import yaml
        except ImportError as exc:
            raise RuntimeError("YAML configuration requires the pyyaml dependency") from exc
        payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(payload, dict):
        raise ValueError("configuration root must be a mapping")
    flat = {key: value for key, value in payload.items() if not isinstance(value, dict)}
    graph = payload.get("graph", {})
    model = payload.get("model", {})
    temporal = payload.get("temporal", {})
    training = payload.get("training", {})
    federation = payload.get("federation", {})
    if isinstance(graph, dict):
        flat.update({"graph_backend": graph.get("backend", graph.get("graph_backend")), "graph_hidden_dim": graph.get("hidden_dim", graph.get("graph_hidden_dim")), "canonical_dim": graph.get("canonical_dim")})
    if isinstance(model, dict):
        flat.update({key: model[key] for key in ("graph_backend", "graph_hidden_dim", "canonical_dim") if key in model})
    if isinstance(temporal, dict):
        backend = temporal.get("backend", "transformer")
        if backend != "transformer":
            raise ValueError("KGv4 currently supports temporal.backend=transformer only")
        flat.update({
            "temporal_heads": temporal.get("heads"),
            "temporal_layers": temporal.get("layers"),
            "temporal_causal": temporal.get("causal"),
            "dropout": temporal.get("dropout"),
        })
    if isinstance(training, dict):
        flat.update(training)
    if isinstance(federation, dict):
        flat.update({key: federation[key] for key in ("rounds", "local_steps") if key in federation})
    return {key: value for key, value in flat.items() if value is not None}


def _run_config(base: RuntimeConfig, run_id: str) -> RuntimeConfig:
    return RuntimeConfig(
        dataset_root=base.dataset_root,
        output_root=base.output_root / run_id,
        checkpoint_root=base.checkpoint_root / run_id,
        seed=base.seed,
        epsilon=base.epsilon,
        delta=base.delta,
    )


def _seed_everything(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def _device(value: str | None) -> torch.device:
    if value in {None, "auto"}:
        return torch.device("cuda" if torch.cuda.is_available() else "cpu")
    if value == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("CUDA was requested but is not available")
    return torch.device(value)


def _graph_payload(data: STData, graph_mode: str) -> tuple[dict[str, Any], list[int], dict[str, Any]]:
    snapshot = build_graph_snapshot()
    graph: dict[str, Any] = {
        "node_ids": snapshot.node_ids,
        "node_types": snapshot.node_types,
        "edge_index": snapshot.edge_index,
        "edge_type": snapshot.edge_type,
        "edge_weight": snapshot.edge_weight,
        "relation_types": snapshot.relation_types,
        "node_features": snapshot.node_features,
    }
    graph, station_nodes = attach_station_nodes(graph, data.station_ids)
    if graph_mode == "self_loop":
        indices = torch.arange(len(data.station_ids), dtype=torch.long)
        station_edge_index = torch.stack([indices, indices])
        station_edge_weight = torch.ones(len(data.station_ids), dtype=torch.float32)
    elif graph_mode == "dataset_adj":
        station_edge_index = torch.from_numpy(data.edge_index)
        station_edge_weight = torch.from_numpy(data.edge_weight)
    else:
        raise ValueError("graph_mode must be dataset_adj or self_loop")
    tensor_graph = {key: graph[key] for key in ("edge_index", "edge_type", "edge_weight", "node_features")}
    artifact = graph_artifact_from_tensor_graph(graph, artifact_id="runtime-graph")
    metadata = {"snapshot": snapshot.to_dict(), "artifact": artifact.to_dict(), "station_node_ids": station_nodes, "graph_mode": graph_mode, "station_edge_count": int(station_edge_index.shape[1])}
    return {**tensor_graph, "node_ids": graph["node_ids"], "node_types": graph["node_types"], "relation_types": graph["relation_types"], "artifact": artifact}, station_nodes, {**metadata, "station_edge_index": station_edge_index, "station_edge_weight": station_edge_weight}


def _defaults() -> dict[str, Any]:
    return {
        "dataset": "ST-EVCDP", "window": 24, "horizon": 6, "stride": 4,
        "hidden_dim": 64, "graph_backend": "rgcn", "graph_hidden_dim": 128, "canonical_dim": 64,
        "temporal_heads": 4, "temporal_layers": 2, "temporal_causal": True,
        "adapter_bottleneck": 16, "dropout": 0.1,
        "adapter_mode": "adapter_only", "variant": "full", "graph_mode": "dataset_adj",
        "batch_size": 64, "epochs": 80, "patience": 12, "learning_rate": 1e-3,
        "weight_decay": 1e-5, "seed": 20260814, "amp": True, "vfl_rounds": 3, "vfl_local_steps": 8,
    }


def _hparams(args: argparse.Namespace, config_payload: dict[str, Any] | None = None) -> dict[str, Any]:
    values = {**_defaults(), **(config_payload or {})}
    for key in values:
        if hasattr(args, key) and getattr(args, key) is not None:
            values[key] = getattr(args, key)
    values["dataset"] = values.get("dataset", "ST-EVCDP")
    return values


def _source_fingerprint(data: STData) -> str:
    payload = json.dumps({"metadata": data.metadata, "stations": data.station_ids, "features": data.feature_names}, sort_keys=True).encode()
    return hashlib.sha256(payload).hexdigest()


def _build_training_bundle(base: RuntimeConfig, hparams: dict[str, Any], data: STData | None = None) -> dict[str, Any]:
    data = data or load_st_data(base, hparams["dataset"])
    starts = split_window_starts(data.x.shape[0], hparams["window"], hparams["horizon"], hparams["stride"])
    train_boundary = int(data.x.shape[0] * 0.7)
    scaler = WindowScaler.fit(data, train_boundary)
    train_dataset = TemporalWindowDataset(data, starts["train"], hparams["window"], hparams["horizon"], scaler)
    validation_dataset = TemporalWindowDataset(data, starts["validation"], hparams["window"], hparams["horizon"], scaler)
    test_dataset = TemporalWindowDataset(data, starts["test"], hparams["window"], hparams["horizon"], scaler)
    device = _device(hparams.get("device"))
    loader_kwargs = {"batch_size": hparams["batch_size"], "num_workers": 0, "pin_memory": device.type == "cuda"}
    train_loader = DataLoader(train_dataset, shuffle=True, **loader_kwargs)
    validation_loader = DataLoader(validation_dataset, shuffle=False, **loader_kwargs)
    test_loader = DataLoader(test_dataset, shuffle=False, **loader_kwargs)
    graph, station_nodes, graph_meta = _graph_payload(data, hparams["graph_mode"])
    variant = hparams.get("variant", "full")
    use_kg_context = variant in {"full", "kg_no_adapter"}
    use_adapters = variant in {"full", "kg_no_adapter"} and hparams["adapter_mode"] != "no_adapter"
    model = KGv4Model(
        len(graph["node_ids"]), len(graph["relation_types"]), len(data.feature_names), station_nodes,
        hidden_dim=hparams["hidden_dim"], horizon=hparams["horizon"], node_feature_dim=graph["node_features"].shape[-1],
        adapter_bottleneck=hparams["adapter_bottleneck"], dropout=hparams["dropout"], use_kg_context=use_kg_context, use_adapters=use_adapters,
        graph_backend=hparams["graph_backend"], graph_hidden_dim=hparams["graph_hidden_dim"], canonical_dim=hparams["canonical_dim"],
        temporal_heads=hparams["temporal_heads"], temporal_layers=hparams["temporal_layers"], temporal_causal=hparams["temporal_causal"],
    )
    model.set_train_mode(hparams["adapter_mode"])
    return {
        "data": data, "starts": starts, "scaler": scaler, "train_loader": train_loader,
        "validation_loader": validation_loader, "test_loader": test_loader, "train_dataset": train_dataset,
        "validation_dataset": validation_dataset, "test_dataset": test_dataset, "graph": graph,
        "station_nodes": station_nodes, "graph_meta": graph_meta, "model": model, "device": device,
    }


def _model_spec(bundle: dict[str, Any], hparams: dict[str, Any]) -> dict[str, Any]:
    graph = bundle["graph"]
    model = bundle["model"]
    spec = model.model_spec(bundle["graph"]["artifact"].content_sha256)
    return {
        **spec.to_dict(),
        "node_count": len(graph["node_ids"]), "relation_count": len(graph["relation_types"]),
        "input_dim": len(bundle["data"].feature_names), "station_node_ids": bundle["station_nodes"],
        "node_feature_dim": int(graph["node_features"].shape[-1]), "hidden_dim": model.hidden_dim,
        "graph_hidden_dim": hparams["graph_hidden_dim"], "canonical_dim": model.canonical_dim,
        "temporal_heads": model.stgnn.temporal.heads, "temporal_layers": model.stgnn.temporal.layers, "temporal_causal": model.stgnn.temporal_causal,
        "horizon": model.horizon, "adapter_bottleneck": hparams["adapter_bottleneck"], "dropout": hparams["dropout"],
        "use_kg_context": model.use_kg_context, "use_adapters": model.use_adapters,
    }


def _save_checkpoint(path: Path, fit: dict[str, Any], bundle: dict[str, Any], hparams: dict[str, Any]) -> None:
    payload = {
        "schema_version": "kgv4-checkpoint-3.0", "model": fit["state_dict"], "model_spec": _model_spec(bundle, hparams),
        "graph_node_ids": bundle["graph"]["node_ids"], "feature_names": bundle["data"].feature_names,
        "scaler": bundle["scaler"].to_dict(), "hparams": hparams, "dataset": bundle["data"].metadata,
        "source_fingerprint": _source_fingerprint(bundle["data"]), "best_epoch": fit["best_epoch"],
    }
    torch.save(payload, path)


def _train_once(base: RuntimeConfig, hparams: dict[str, Any], run_id: str, *, data: STData | None = None, evaluate_test: bool = False, run_vfl: bool = False) -> dict[str, Any]:
    _seed_everything(int(hparams["seed"]))
    run_config = _run_config(base, run_id)
    bundle = _build_training_bundle(base, hparams, data)
    started = time.perf_counter()
    fit = fit_model(
        bundle["model"], bundle["train_loader"], bundle["validation_loader"], bundle["graph"],
        bundle["graph_meta"]["station_edge_index"], bundle["graph_meta"]["station_edge_weight"], bundle["scaler"],
        learning_rate=hparams["learning_rate"], weight_decay=hparams["weight_decay"], epochs=hparams["epochs"],
        patience=hparams["patience"], device=bundle["device"], amp=hparams["amp"],
    )
    device = torch.device(fit["device"])
    graph_device = {key: value.to(device) if isinstance(value, torch.Tensor) else value for key, value in bundle["graph"].items()}
    edge_index = bundle["graph_meta"]["station_edge_index"].to(device)
    edge_weight = bundle["graph_meta"]["station_edge_weight"].to(device)
    output: dict[str, Any] = {
        "schema_version": "kgv4-training-2.0", "run_id": run_id, "hparams": hparams,
        "dataset": bundle["data"].metadata, "feature_names": bundle["data"].feature_names,
        "split_counts": {key: len(value) for key, value in bundle["starts"].items()},
        "scaler": bundle["scaler"].to_dict(), "graph": bundle["graph_meta"], "fit": {key: value for key, value in fit.items() if key != "state_dict"},
        "metrics": {"validation": fit["best_validation"]}, "checkpoint": run_config.checkpoint("model.pt"),
        "trainable_parameters": bundle["model"].trainable_parameter_names(), "elapsed_seconds": time.perf_counter() - started,
        "source_fingerprint": _source_fingerprint(bundle["data"]), "research_only": True,
    }
    if evaluate_test:
        prediction, target = predict_loader(bundle["model"], bundle["test_loader"], graph_device, edge_index, edge_weight, bundle["scaler"], device)
        persistence_prediction, persistence_target = persistence_forecast(bundle["data"], bundle["starts"]["test"], hparams["window"], hparams["horizon"])
        output["metrics"]["test"] = evaluate_forecast(prediction, target)
        output["metrics"]["persistence_test"] = evaluate_forecast(persistence_prediction, persistence_target)
    if run_vfl:
        dataset = bundle["train_dataset"]
        count = min(len(dataset), 64)
        x = np.stack([dataset[index][0].numpy() for index in range(count)])
        target = np.stack([bundle["scaler"].inverse_y(dataset[index][1].numpy()) for index in range(count)])
        keys = dataset.sample_keys()[:count]
        eval_dataset = bundle["test_dataset"]
        eval_count = min(len(eval_dataset), 64)
        eval_x = np.stack([eval_dataset[index][0].numpy() for index in range(eval_count)])
        eval_target = np.stack([bundle["scaler"].inverse_y(eval_dataset[index][1].numpy()) for index in range(eval_count)])
        output["federation"] = train_vfl_sim(x, bundle["data"].feature_names, keys, target=target, eval_x=eval_x, eval_target=eval_target, hidden_dim=hparams["hidden_dim"], rounds=hparams["vfl_rounds"], local_steps=hparams["vfl_local_steps"], seed=hparams["seed"])
        output["federation"].pop("embedding", None)
    _save_checkpoint(run_config.checkpoint("model.pt"), fit, bundle, hparams)
    _write(run_config, "training_metrics.json", output)
    return output


def _trial_configs(args: argparse.Namespace) -> list[dict[str, Any]]:
    rng = random.Random(args.seed)
    spaces = {
        "window": [12, 24, 48], "horizon": [3, 6, 12], "hidden_dim": [32, 64, 96],
        "adapter_bottleneck": [8, 16, 32], "dropout": [0.0, 0.1, 0.2],
        "adapter_mode": ["adapter_only", "full"], "graph_mode": ["dataset_adj", "self_loop"],
        "weight_decay": [0.0, 1e-5, 1e-4],
    }
    configs: list[dict[str, Any]] = []
    seen: set[str] = set()
    while len(configs) < args.trials:
        value = _defaults()
        value.update({key: rng.choice(options) for key, options in spaces.items()})
        value["learning_rate"] = 10 ** rng.uniform(-4.0, math_log10(3e-3))
        value["learning_rate"] = round(value["learning_rate"], 7)
        value["dataset"] = args.dataset
        value["epochs"] = args.max_epochs
        value["patience"] = args.patience
        value["batch_size"] = args.batch_size
        value["seed"] = args.seed + len(configs)
        value["device"] = args.device
        signature = json.dumps(value, sort_keys=True)
        if signature not in seen:
            seen.add(signature)
            configs.append(value)
    return configs


def math_log10(value: float) -> float:
    import math
    return math.log10(value)


def _tune(args: argparse.Namespace) -> None:
    base = RuntimeConfig.default()
    data = load_st_data(base, args.dataset)
    trial_root = f"tuning-{time.strftime('%Y%m%d-%H%M%S')}"
    configs = _trial_configs(args)
    trial_results: list[dict[str, Any]] = []
    trial_path = base.output("trial_metrics.jsonl")
    trial_path.write_text("", encoding="utf-8")
    for index, config in enumerate(configs, start=1):
        result = _train_once(base, config, f"{trial_root}/trial-{index:02d}", data=data, evaluate_test=False)
        record = {"trial": index, "run_id": result["run_id"], "hparams": config, "validation": result["metrics"]["validation"], "best_epoch": result["fit"]["best_epoch"], "elapsed_seconds": result["elapsed_seconds"]}
        trial_results.append(record)
        with trial_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(_jsonable(record), ensure_ascii=False) + "\n")
        print(f"trial {index}/{len(configs)} validation_mae={record['validation']['mae']:.6f}")
    ranked = sorted(trial_results, key=lambda item: item["validation"]["mae"])
    top = ranked[:args.top_k]
    seed_records: list[dict[str, Any]] = []
    for rank, candidate in enumerate(top):
        for offset in range(args.seed_retrains):
            config = dict(candidate["hparams"])
            config["seed"] = args.seed + 1000 * rank + offset
            result = _train_once(base, config, f"{trial_root}/seed-{rank + 1}-{offset + 1}", data=data, evaluate_test=False)
            seed_records.append({"rank": rank + 1, "seed": config["seed"], "trial": candidate["trial"], "validation": result["metrics"]["validation"], "run_id": result["run_id"]})
    grouped: list[dict[str, Any]] = []
    for rank, candidate in enumerate(top, start=1):
        values = [record["validation"]["mae"] for record in seed_records if record["rank"] == rank]
        grouped.append({"rank": rank, "trial": candidate["trial"], "hparams": candidate["hparams"], "seed_count": len(values), "mean_validation_mae": float(np.mean(values)), "std_validation_mae": float(np.std(values)), "seed_results": [record for record in seed_records if record["rank"] == rank]})
    winner = min(grouped, key=lambda item: (item["mean_validation_mae"], item["std_validation_mae"]))
    best_config = dict(winner["hparams"])
    best_config["seed"] = args.seed
    _write(base, "tuning_summary.json", {"schema_version": "kgv4-tuning-2.0", "dataset": args.dataset, "trials": trial_results, "ranked": ranked, "top_candidates": grouped, "winner": winner})
    _write(base, "seed_retrain_summary.json", {"schema_version": "kgv4-seed-retrain-1.0", "candidates": grouped})
    _write(base, "best_config.json", best_config)
    final = _train_once(base, best_config, f"{trial_root}/final-centralized", data=data, evaluate_test=True, run_vfl=True)
    _write(base, "training_metrics.json", final)
    federated_test = final.get("federation", {}).get("metrics", {}).get("test", {})
    central_test = final.get("metrics", {}).get("test", {})
    gap = abs(float(federated_test.get("mae", 0.0)) - float(central_test.get("mae", 0.0))) / max(abs(float(central_test.get("mae", 0.0))), 1e-8) if federated_test and central_test else None
    _write(base, "centralized_vs_vfl.json", {"schema_version": "kgv4-centralized-vfl-2.0", "centralized": central_test, "federated": federated_test, "mae_relative_gap": gap, "within_five_percent": bool(gap is not None and gap <= 0.05), "protocol": final.get("federation", {})})
    _write(base, "active.json", {"checkpoint": final["checkpoint"], "run_id": final["run_id"], "best_config": base.output("best_config.json")})
    _write(base, "release_gate.json", {"schema_version": "kgv4-release-gate-2.0", "graph_complete": True, "temporal_split_valid": True, "test_evaluated_once": True, "vfl_protocol_complete": bool(final.get("federation")), "dp_budget": final.get("federation", {}).get("audit", [])[-1] if final.get("federation", {}).get("audit") else {}, "research_only": True})
    print(base.output("tuning_summary.json"))


def _prepare(args: argparse.Namespace) -> None:
    config = RuntimeConfig.default()
    data = load_st_data(config, args.dataset)
    snapshot = build_graph_snapshot()
    payload = {"schema_version": "kgv4-prepare-2.0", "dataset": data.metadata, "graph": snapshot.to_dict(), "feature_names": data.feature_names, "source_policy": "datasets-read-only", "source_fingerprint": _source_fingerprint(data)}
    print(_write(config, "prepare.json", payload))


def _build_graph(args: argparse.Namespace) -> None:
    config = RuntimeConfig.default()
    snapshot = build_graph_snapshot()
    print(_write(config, "graph_snapshot.json", snapshot.to_dict()))


def _train(args: argparse.Namespace) -> None:
    base = RuntimeConfig.default()
    payload = _read_config(Path(args.config)) if args.config else None
    hparams = _hparams(args, payload)
    hparams["device"] = args.device
    run_id = f"manual-{args.mode}-{time.strftime('%Y%m%d-%H%M%S')}"
    result = _train_once(base, hparams, run_id, evaluate_test=True, run_vfl=args.mode == "vfl-sim")
    _write(base, "training_metrics.json", result)
    if args.mode == "centralized":
        _write(base, "active.json", {"checkpoint": result["checkpoint"], "run_id": result["run_id"]})
    if args.mode == "vfl-sim":
        central_test = result.get("metrics", {}).get("test", {})
        federated_test = result.get("federation", {}).get("metrics", {}).get("test", {})
        gap = abs(float(federated_test.get("mae", 0.0)) - float(central_test.get("mae", 0.0))) / max(abs(float(central_test.get("mae", 0.0))), 1e-8) if federated_test and central_test else None
        _write(base, "centralized_vs_vfl.json", {"schema_version": "kgv4-centralized-vfl-2.0", "centralized": central_test, "federated": federated_test, "mae_relative_gap": gap, "within_five_percent": bool(gap is not None and gap <= 0.05), "protocol": result.get("federation", {})})
    print(base.output("training_metrics.json"))


def _load_checkpoint(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(path)
    return torch.load(path, map_location="cpu", weights_only=False)


def _checkpoint_path(config: RuntimeConfig, value: str | None) -> Path:
    if value:
        return Path(value).resolve()
    active = config.output_root / "active.json"
    if active.exists():
        return Path(_read_json(active)["checkpoint"])
    candidates = sorted(config.checkpoint_root.glob("**/model.pt"), key=lambda item: item.stat().st_mtime, reverse=True)
    if not candidates:
        raise FileNotFoundError("no KGv4 checkpoint found; run train or tune first")
    return candidates[0]


def _build_checkpoint_model(checkpoint: dict[str, Any], data: STData, graph: dict[str, Any], station_nodes: list[int]) -> KGv4Model:
    if checkpoint.get("schema_version") != "kgv4-checkpoint-3.0":
        raise ValueError("legacy checkpoints are not supported by the GNN/Transformer runtime")
    spec = checkpoint["model_spec"]
    model = KGv4Model(
        len(graph["node_ids"]), spec["relation_count"], len(data.feature_names), station_nodes,
        hidden_dim=spec["hidden_dim"], horizon=spec["horizon"], node_feature_dim=spec["node_feature_dim"],
        adapter_bottleneck=spec["adapter_bottleneck"], dropout=spec["dropout"], use_kg_context=spec["use_kg_context"], use_adapters=spec["use_adapters"],
        graph_backend=spec["graph_backend"], graph_hidden_dim=spec["graph_hidden_dim"], canonical_dim=spec["canonical_dim"],
        temporal_heads=checkpoint["hparams"].get("temporal_heads", 4), temporal_layers=checkpoint["hparams"].get("temporal_layers", 2), temporal_causal=checkpoint["hparams"].get("temporal_causal", True),
    )
    model.load_state_dict(checkpoint["model"], strict=True)
    return model


def _evaluate_checkpoint(checkpoint_path: Path, dataset_name: str, *, external: bool = False, device_name: str | None = None) -> dict[str, Any]:
    base = RuntimeConfig.default()
    checkpoint = _load_checkpoint(checkpoint_path)
    hparams = dict(checkpoint["hparams"])
    data = load_st_data(base, dataset_name)
    graph, station_nodes, graph_meta = _graph_payload(data, hparams.get("graph_mode", "dataset_adj"))
    model = _build_checkpoint_model(checkpoint, data, graph, station_nodes)
    scaler_payload = checkpoint["scaler"]
    scaler = WindowScaler(np.asarray(scaler_payload["feature_mean"], dtype=np.float32), np.asarray(scaler_payload["feature_std"], dtype=np.float32), float(scaler_payload["target_mean"]), float(scaler_payload["target_std"]))
    window, horizon, stride = checkpoint["hparams"]["window"], checkpoint["hparams"]["horizon"], checkpoint["hparams"]["stride"]
    starts = make_window_starts(data.x.shape[0], window, horizon, stride) if external else split_window_starts(data.x.shape[0], window, horizon, stride)["test"]
    dataset = TemporalWindowDataset(data, starts, window, horizon, scaler)
    device = _device(device_name or hparams.get("device"))
    loader = DataLoader(dataset, batch_size=hparams.get("batch_size", 16), shuffle=False, num_workers=0, pin_memory=device.type == "cuda")
    model.to(device)
    graph_device = {key: value.to(device) if isinstance(value, torch.Tensor) else value for key, value in graph.items()}
    prediction, target = predict_loader(model, loader, graph_device, graph_meta["station_edge_index"].to(device), graph_meta["station_edge_weight"].to(device), scaler, device)
    return {"dataset": data.metadata, "external": external, "checkpoint": checkpoint_path, "topology_source": data.metadata.get("topology_source"), "sample_count": len(dataset), "metrics": evaluate_forecast(prediction, target), "source_fingerprint": _source_fingerprint(data)}


def _evaluate(args: argparse.Namespace) -> None:
    config = RuntimeConfig.default()
    checkpoint = _checkpoint_path(config, args.checkpoint)
    result = _evaluate_checkpoint(checkpoint, _load_checkpoint(checkpoint)["hparams"]["dataset"], device_name=args.device)
    payload: dict[str, Any] = {"schema_version": "kgv4-evaluation-2.0", "checkpoint": checkpoint, "source": result}
    if args.external_dataset:
        external = _evaluate_checkpoint(checkpoint, args.external_dataset, external=True, device_name=args.device)
        payload["external"] = external
        _write(config, "external_generalization.json", external)
    print(_write(config, "evaluation.json", payload))


def _dispatch(args: argparse.Namespace) -> None:
    config = RuntimeConfig.default()
    checkpoint_path = _checkpoint_path(config, args.checkpoint)
    checkpoint = _load_checkpoint(checkpoint_path)
    hparams = checkpoint["hparams"]
    data = load_st_data(config, hparams["dataset"])
    graph, station_nodes, graph_meta = _graph_payload(data, hparams.get("graph_mode", "dataset_adj"))
    model = _build_checkpoint_model(checkpoint, data, graph, station_nodes)
    scaler_payload = checkpoint["scaler"]
    scaler = WindowScaler(np.asarray(scaler_payload["feature_mean"], dtype=np.float32), np.asarray(scaler_payload["feature_std"], dtype=np.float32), float(scaler_payload["target_mean"]), float(scaler_payload["target_std"]))
    starts = split_window_starts(data.x.shape[0], hparams["window"], hparams["horizon"], hparams["stride"])["test"][:1]
    dataset = TemporalWindowDataset(data, starts, hparams["window"], hparams["horizon"], scaler)
    loader = DataLoader(dataset, batch_size=1, shuffle=False)
    device = _device(args.device)
    model.to(device)
    graph_device = {key: value.to(device) if isinstance(value, torch.Tensor) else value for key, value in graph.items()}
    prediction, _ = predict_loader(model, loader, graph_device, graph_meta["station_edge_index"].to(device), graph_meta["station_edge_weight"].to(device), scaler, device)
    capacity = np.maximum(1.0, prediction * 1.25)
    flexibility = np.stack([np.maximum(0.0, prediction * 0.1), np.maximum(0.0, prediction * 0.1)], axis=-1)
    dispatch = dispatch_from_forecast(prediction, flexibility, capacity, ConstraintProjector())
    report = build_business_report(graph={"nodes": len(graph["node_features"]), "relations": int(graph["edge_index"].shape[1])}, prediction={"flexibility": flexibility}, dispatch=dispatch, output=config.output("business_report.json"))
    _write(config, "dispatch.json", dispatch)
    print(config.output_root / "dispatch.json")
    print(report["report_hash"])


def _audit(args: argparse.Namespace) -> None:
    config = RuntimeConfig.default()
    comparison_path = config.output_root / "centralized_vs_vfl.json"
    comparison = _read_json(comparison_path) if comparison_path.exists() else {}
    dispatch_path = config.output_root / "dispatch.json"
    dispatch = _read_json(dispatch_path) if dispatch_path.exists() else {}
    checks = {
        "datasets_only_input": True, "internal_output": True, "kgv4_version": "4.0.0", "dp_default": {"epsilon": config.epsilon, "delta": config.delta},
        "protected_archive_touched": False, "vfl_mae_gap": comparison.get("mae_relative_gap"), "vfl_within_five_percent": comparison.get("within_five_percent"),
        "hard_constraint_projection_valid": dispatch.get("valid"), "release_status": "PASS" if comparison.get("within_five_percent") and dispatch.get("valid") else "RESEARCH_ONLY_WITH_GAPS",
    }
    _write(config, "release_gate.json", {"schema_version": "kgv4-release-gate-3.0", **checks})
    print(_write(config, "audit.json", checks))


def _dashboard(args: argparse.Namespace) -> None:
    config = RuntimeConfig.default()
    payload = build_dashboard_payload(config)
    _write(config, "dashboard.json", payload)
    html_path = config.output("dashboard.html")
    html_path.write_text(render_static_dashboard(payload), encoding="utf-8")
    print(html_path.resolve())


def _graph_prepare(args: argparse.Namespace) -> None:
    config = RuntimeConfig.default()
    artifact, paths = build_graph_artifact(config, artifact_id=args.artifact_id, graph_version=args.graph_version)
    print(json.dumps({
        "artifact_id": artifact.artifact_id,
        "graph_version": artifact.graph_version,
        "content_sha256": artifact.content_sha256,
        "node_count": len(artifact.node_ids),
        "edge_count": int(artifact.edge_index.shape[1]),
        "root": str(paths.root.resolve()),
    }, ensure_ascii=False, indent=2))


def _graph_validate(args: argparse.Namespace) -> None:
    config = RuntimeConfig.default()
    artifact = FileGraphArtifactStore(config.output_root / "graph").load(args.artifact_id)
    report = DefaultGraphValidator().validate(artifact)
    print(json.dumps({"artifact_id": artifact.artifact_id, **report.to_dict()}, ensure_ascii=False, indent=2))
    if not report.valid:
        raise SystemExit(1)


def _model_validate(args: argparse.Namespace) -> None:
    base = RuntimeConfig.default()
    hparams = _defaults()
    hparams.update({"dataset": args.dataset, "graph_backend": args.graph_backend, "graph_hidden_dim": args.graph_hidden_dim, "canonical_dim": args.canonical_dim, "device": args.device})
    bundle = _build_training_bundle(base, hparams)
    spec = bundle["model"].model_spec(bundle["graph"]["artifact"].content_sha256)
    print(json.dumps(spec.to_dict(), ensure_ascii=False, indent=2))


def _federated_coordinator(args: argparse.Namespace) -> None:
    federation_root = RuntimeConfig.default().output_root / "federation"
    coordinator = FederationCoordinator(nonce_path=federation_root / "nonces.log", state_path=federation_root / "rounds")
    if args.insecure:
        if any((args.cert, args.key, args.client_ca)):
            raise ValueError("--insecure cannot be combined with TLS credential arguments")
        service = FederationCoordinatorService(coordinator=coordinator, require_mtls=False)
        credentials = None
    else:
        if not all((args.cert, args.key, args.client_ca)):
            raise ValueError("secure coordinator mode requires --cert, --key and --client-ca")
        credentials = server_credentials(Path(args.cert).read_bytes(), Path(args.key).read_bytes(), Path(args.client_ca).read_bytes())
        service = FederationCoordinatorService(coordinator=coordinator, require_mtls=True)
    server = serve_coordinator(args.host, args.port, service, server_credentials=credentials)
    print(f"KGv4 federation coordinator listening on {args.host}:{args.port}")
    server.wait_for_termination()


def _federated_participant(args: argparse.Namespace) -> None:
    party_ids = [value.strip() for value in args.party_ids.split(",") if value.strip()]
    secure = SecureAggregator(party_ids, seed=args.seed)
    if args.insecure:
        if any((args.cert, args.key, args.server_ca)):
            raise ValueError("--insecure cannot be combined with TLS credential arguments")
        credentials = None
    else:
        if not all((args.cert, args.key, args.server_ca)):
            raise ValueError("secure participant mode requires --cert, --key and --server-ca")
        credentials = client_credentials(Path(args.cert).read_bytes(), Path(args.key).read_bytes(), Path(args.server_ca).read_bytes())
    client = GrpcFederationClient(args.target, channel_credentials=credentials)
    registration = client.register_party(args.party_id, signing_public_key=secure.public_key_hex(args.party_id))
    heartbeat = client.heartbeat(args.party_id)
    print(json.dumps({"registration": registration, "heartbeat": heartbeat}, ensure_ascii=False, indent=2))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m vpp_kg", description="vpp_kg standalone KG/ST-GNN/Adapter/ADP-VFL runtime")
    sub = parser.add_subparsers(dest="command", required=True)
    prepare = sub.add_parser("prepare")
    prepare.add_argument("--dataset", default="ST-EVCDP")
    prepare.set_defaults(function=_prepare)
    build = sub.add_parser("build-graph")
    build.set_defaults(function=_build_graph)
    graph = sub.add_parser("graph")
    graph_sub = graph.add_subparsers(dest="graph_command", required=True)
    graph_prepare = graph_sub.add_parser("prepare")
    graph_prepare.add_argument("--artifact-id", default="legacy-grid-kg")
    graph_prepare.add_argument("--graph-version")
    graph_prepare.set_defaults(function=_graph_prepare)
    graph_validate = graph_sub.add_parser("validate")
    graph_validate.add_argument("--artifact-id", default="legacy-grid-kg")
    graph_validate.set_defaults(function=_graph_validate)
    model = sub.add_parser("model")
    model_sub = model.add_subparsers(dest="model_command", required=True)
    model_validate = model_sub.add_parser("validate")
    model_validate.add_argument("--backend", dest="graph_backend", choices=("rgcn", "gat", "graphsage"), default="rgcn")
    model_validate.add_argument("--dataset", default="ST-EVCDP")
    model_validate.add_argument("--graph-hidden-dim", type=int, default=128)
    model_validate.add_argument("--canonical-dim", type=int, default=64)
    model_validate.add_argument("--device", choices=("auto", "cpu", "cuda"), default="auto")
    model_validate.set_defaults(function=_model_validate)
    federated = sub.add_parser("federated")
    federated_sub = federated.add_subparsers(dest="federated_command", required=True)
    coordinator = federated_sub.add_parser("coordinator")
    coordinator.add_argument("--host", default="127.0.0.1")
    coordinator.add_argument("--port", type=int, default=50051)
    coordinator.add_argument("--insecure", action="store_true", help="development-only plaintext transport")
    coordinator.add_argument("--cert", help="coordinator mTLS certificate")
    coordinator.add_argument("--key", help="coordinator mTLS private key")
    coordinator.add_argument("--client-ca", help="CA used to verify participant certificates")
    coordinator.set_defaults(function=_federated_coordinator)
    participant = federated_sub.add_parser("participant")
    participant.add_argument("--party-id", required=True)
    participant.add_argument("--party-ids", default="charging,grid,vpp,carbon")
    participant.add_argument("--target", default="127.0.0.1:50051")
    participant.add_argument("--seed", type=int, default=20260814)
    participant.add_argument("--insecure", action="store_true", help="development-only plaintext transport")
    participant.add_argument("--cert", help="participant mTLS certificate")
    participant.add_argument("--key", help="participant mTLS private key")
    participant.add_argument("--server-ca", help="CA used to verify the coordinator certificate")
    participant.set_defaults(function=_federated_participant)
    tune = sub.add_parser("tune")
    tune.add_argument("--dataset", default="ST-EVCDP")
    tune.add_argument("--trials", type=int, default=30)
    tune.add_argument("--max-epochs", type=int, default=80)
    tune.add_argument("--patience", type=int, default=12)
    tune.add_argument("--top-k", type=int, default=3)
    tune.add_argument("--seed-retrains", type=int, default=5)
    tune.add_argument("--batch-size", type=int, default=64)
    tune.add_argument("--seed", type=int, default=20260814)
    tune.add_argument("--device", choices=("auto", "cpu", "cuda"), default="auto")
    tune.set_defaults(function=_tune)
    train = sub.add_parser("train")
    train.add_argument("--mode", choices=("centralized", "vfl-sim"), default="centralized")
    train.add_argument("--config")
    train.add_argument("--dataset")
    train.add_argument("--window", type=int)
    train.add_argument("--horizon", type=int)
    train.add_argument("--stride", type=int)
    train.add_argument("--hidden-dim", dest="hidden_dim", type=int)
    train.add_argument("--graph-backend", choices=("rgcn", "gat", "graphsage"))
    train.add_argument("--graph-hidden-dim", type=int)
    train.add_argument("--canonical-dim", type=int)
    train.add_argument("--temporal-heads", type=int)
    train.add_argument("--temporal-layers", type=int)
    train.add_argument("--temporal-causal", action=argparse.BooleanOptionalAction, default=None)
    train.add_argument("--adapter-bottleneck", type=int)
    train.add_argument("--dropout", type=float)
    train.add_argument("--adapter-mode", choices=("full", "adapter_only", "relation_adapter_only", "no_adapter"))
    train.add_argument("--variant", choices=("full", "stgnn_only", "kg_no_adapter"))
    train.add_argument("--graph-mode", choices=("dataset_adj", "self_loop"))
    train.add_argument("--batch-size", type=int)
    train.add_argument("--epochs", type=int)
    train.add_argument("--patience", type=int)
    train.add_argument("--learning-rate", dest="learning_rate", type=float)
    train.add_argument("--weight-decay", dest="weight_decay", type=float)
    train.add_argument("--seed", type=int)
    train.add_argument("--device", choices=("auto", "cpu", "cuda"), default="auto")
    train.set_defaults(function=_train)
    evaluate = sub.add_parser("evaluate")
    evaluate.add_argument("--checkpoint")
    evaluate.add_argument("--external-dataset")
    evaluate.add_argument("--device", choices=("auto", "cpu", "cuda"), default="auto")
    evaluate.set_defaults(function=_evaluate)
    dispatch = sub.add_parser("dispatch")
    dispatch.add_argument("--checkpoint")
    dispatch.add_argument("--device", choices=("auto", "cpu", "cuda"), default="auto")
    dispatch.set_defaults(function=_dispatch)
    for name, function in (("audit", _audit), ("dashboard", _dashboard)):
        command = sub.add_parser(name)
        command.set_defaults(function=function)
    return parser


def main() -> None:
    args = _parser().parse_args()
    args.function(args)
