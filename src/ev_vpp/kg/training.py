"""Training workflows for KG v2 models, using only main-repository data."""

from __future__ import annotations

import copy
import hashlib
import json
import math
import random
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.linear_model import LogisticRegression, Ridge
from torch.utils.data import DataLoader, TensorDataset

from ev_vpp.kg.datasets import (
    EpisodeGraphDataset,
    ForecastWindowDataset,
    load_episode_bundle,
    load_forecast_bundle,
    preprocessing_manifest,
    split_indices,
)
from ev_vpp.kg.builder import fit_vehicle_classes
from ev_vpp.kg.models import (
    HeteroTemporalKGModel,
    LSTMBaseline,
    MultiModalAutoEncoder,
    RecommendationRanker,
    SpatioTemporalGNN,
    change_weighted_loss,
    multitask_loss,
)
from ev_vpp.kg.schema import KG_SCHEMA_VERSION, SCENARIOS, TEST_DAYS, TRAIN_DAYS, VAL_DAYS
from ev_vpp.kg.validation import model_quality_gate
from ev_vpp.learning.aggregation import state_dict_weighted_average
from ev_vpp.learning.metrics import metrics_from_arrays, search_threshold
from ev_vpp.paths import CONFIG_DIR, KG_DIR, OUTPUT_DIR


KG_OUTPUT_DIR = OUTPUT_DIR / "kg"
KG_MODEL_DIR = KG_OUTPUT_DIR / "models"
KG_METRIC_DIR = KG_OUTPUT_DIR / "metrics"
KG_SCORE_DIR = KG_DIR / "scores"


def set_seed(seed=42):
    random.seed(seed); np.random.seed(seed); torch.manual_seed(seed)


def ensure_dirs():
    for path in [KG_MODEL_DIR, KG_METRIC_DIR, KG_SCORE_DIR, KG_DIR / "embeddings"]:
        path.mkdir(parents=True, exist_ok=True)


def save_json(payload, path: Path):
    def clean(value):
        if isinstance(value, dict): return {str(k): clean(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)): return [clean(v) for v in value]
        if isinstance(value, np.generic): return clean(value.item())
        if isinstance(value, float) and not math.isfinite(value): return None
        return value
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(clean(payload), ensure_ascii=False, indent=2), encoding="utf-8")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _kg_provenance() -> dict:
    hashes = json.loads((KG_DIR / "source_hashes.json").read_text(encoding="utf-8"))
    return {
        "graph_version": KG_SCHEMA_VERSION,
        "graph_sha256": {
            name: _sha256(KG_DIR / name)
            for name in ("nodes.csv", "edges.csv", "correlation_edges.csv", "temporal_5min.csv")
        },
        "raw_file_hashes": hashes,
        "data_split": {
            "train": list(TRAIN_DAYS), "validation": list(VAL_DAYS), "test": list(TEST_DAYS)
        },
    }


def _carbon_factor() -> tuple[float, str]:
    policy = json.loads((CONFIG_DIR / "carbon_credit_policy.json").read_text(encoding="utf-8"))
    return float(policy["regional_baseline_ci_g_per_kwh"]["national"]) / 1000.0, str(policy["factor_version"])


def _device():
    return torch.device("cuda" if torch.cuda.is_available() else "cpu")


def _pos_weight(values, device):
    values = np.asarray(values)
    positive = max(float((values > 0.5).sum()), 1.0)
    negative = float(len(values)) - positive
    return torch.tensor(max(1.0, negative / positive), device=device)


def _new_flex_model(bundle, device):
    return HeteroTemporalKGModel(
        numeric_dim=bundle.numeric.shape[1],
        relation_cardinalities=bundle.relation_cardinalities,
        temporal_dim=bundle.temporal.shape[2],
        hidden_dim=64,
        heads=4,
    ).to(device)


def _train_flex_epoch(model, loader, optimizer, device, flex_weight, dispatch_weight):
    model.train(); total = 0.0; count = 0
    for batch in loader:
        batch = {key: value.to(device) for key, value in batch.items()}
        optimizer.zero_grad()
        output = model(batch["numeric"], batch["relations"], batch["temporal"])
        loss = multitask_loss(output, batch, flex_weight, dispatch_weight)
        loss.backward(); torch.nn.utils.clip_grad_norm_(model.parameters(), 5.0); optimizer.step()
        total += float(loss.detach()) * len(batch["numeric"]); count += len(batch["numeric"])
    return total / max(count, 1)


@torch.no_grad()
def _collect_flex(model, loader, device):
    model.eval(); result = {name: [] for name in ["labels", "probs", "dispatch_labels", "dispatch_probs", "margins", "margin_preds"]}
    for batch in loader:
        batch = {key: value.to(device) for key, value in batch.items()}
        output = model(batch["numeric"], batch["relations"], batch["temporal"])
        result["labels"].extend(batch["flexible"].cpu().numpy())
        result["probs"].extend(torch.sigmoid(output["flexible_logit"]).cpu().numpy())
        result["dispatch_labels"].extend(batch["dispatchable"].cpu().numpy())
        result["dispatch_probs"].extend(torch.sigmoid(output["dispatchable_logit"]).cpu().numpy())
        result["margins"].extend(batch["margin"].cpu().numpy())
        result["margin_preds"].extend(output["margin"].cpu().numpy())
    return {key: np.asarray(value) for key, value in result.items()}


def _thresholds(arrays):
    flex = search_threshold(arrays["labels"], arrays["probs"], metric="f1")
    candidates = []
    for threshold in np.linspace(0.05, 0.95, 19):
        metrics = metrics_from_arrays(
            arrays["labels"], arrays["probs"], arrays["dispatch_labels"], arrays["dispatch_probs"],
            arrays["margins"], arrays["margin_preds"], flexible_threshold=flex.threshold,
            dispatchable_threshold=float(threshold),
        )
        candidates.append(metrics)
    eligible = [item for item in candidates if item["dispatchable_recall"] >= 0.8]
    chosen = min(eligible, key=lambda item: (item["false_dispatch_rate"], -item["dispatchable_f1"])) if eligible else max(
        candidates, key=lambda item: (item["dispatchable_recall"], item["dispatchable_f1"])
    )
    return flex.threshold, chosen["dispatchable_threshold"]


def _flex_metrics(model, loader, device, thresholds):
    arrays = _collect_flex(model, loader, device)
    return metrics_from_arrays(
        arrays["labels"], arrays["probs"], arrays["dispatch_labels"], arrays["dispatch_probs"],
        arrays["margins"], arrays["margin_preds"], flexible_threshold=thresholds[0], dispatchable_threshold=thresholds[1],
    )


def _tabular_baseline(bundle, train_idx, val_idx, test_idx, thresholds):
    """Report a main-data-only comparison baseline; never used by governance."""
    features = np.concatenate([bundle.numeric, bundle.relations.astype(np.float32)], axis=1)
    train_frame = bundle.frame.iloc[train_idx]
    flex_model = LogisticRegression(max_iter=300, random_state=42).fit(
        features[train_idx], train_frame["Flexible_Label"].to_numpy()
    )
    dispatch_model = LogisticRegression(max_iter=300, random_state=42).fit(
        features[train_idx], train_frame["Dispatchable_Flexible_Label"].to_numpy()
    )
    margin_model = Ridge(alpha=1.0).fit(features[train_idx], train_frame["Flex_Margin_h"].to_numpy())

    result = {}
    for split_name, indices in (("validation", val_idx), ("test", test_idx)):
        frame = bundle.frame.iloc[indices]
        result[split_name] = metrics_from_arrays(
            frame["Flexible_Label"].to_numpy(), flex_model.predict_proba(features[indices])[:, 1],
            frame["Dispatchable_Flexible_Label"].to_numpy(), dispatch_model.predict_proba(features[indices])[:, 1],
            frame["Flex_Margin_h"].to_numpy(), margin_model.predict(features[indices]),
            flexible_threshold=thresholds[0], dispatchable_threshold=thresholds[1],
        )
    return result


def train_flexibility(epochs=10):
    ensure_dirs(); set_seed(); device = _device(); bundle = load_episode_bundle()
    train_idx, val_idx, test_idx = split_indices(bundle.frame)
    loaders = [
        DataLoader(EpisodeGraphDataset(bundle, idx), batch_size=64, shuffle=shuffle)
        for idx, shuffle in [(train_idx, True), (val_idx, False), (test_idx, False)]
    ]
    model = _new_flex_model(bundle, device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=1e-3, weight_decay=1e-4)
    flex_weight = _pos_weight(bundle.frame.iloc[train_idx]["Flexible_Label"], device)
    dispatch_weight = _pos_weight(bundle.frame.iloc[train_idx]["Dispatchable_Flexible_Label"], device)
    history=[]; best=None; best_loss=float("inf"); stale=0
    for epoch in range(1, epochs + 1):
        loss = _train_flex_epoch(model, loaders[0], optimizer, device, flex_weight, dispatch_weight)
        arrays = _collect_flex(model, loaders[1], device)
        val_loss = float(mean_absolute_error(arrays["margins"], arrays["margin_preds"]))
        history.append({"epoch": epoch, "train_loss": loss, "val_margin_mae": val_loss})
        if val_loss < best_loss:
            best_loss=val_loss; stale=0; best=copy.deepcopy(model.state_dict())
        else:
            stale += 1
            if stale >= 3: break
    if best is not None: model.load_state_dict(best)
    thresholds = _thresholds(_collect_flex(model, loaders[1], device))
    val_metrics = _flex_metrics(model, loaders[1], device, thresholds)
    test_metrics = _flex_metrics(model, loaders[2], device, thresholds)
    artifact = {
        "schema_version": KG_SCHEMA_VERSION, "model_type": "HeteroTemporalKGModel", "fit_days": list(TRAIN_DAYS),
        "validation_days": list(VAL_DAYS), "test_days": list(TEST_DAYS),
        "thresholds": {"flexible": thresholds[0], "dispatchable": thresholds[1]},
        "preprocessing": preprocessing_manifest(bundle), "val": val_metrics, "test": test_metrics, "history": history,
        "tabular_baseline": _tabular_baseline(bundle, train_idx, val_idx, test_idx, thresholds),
        **_kg_provenance(),
    }
    torch.save({"state_dict": model.state_dict(), "manifest": artifact}, KG_MODEL_DIR / "flexibility.pt")
    save_json(artifact, KG_METRIC_DIR / "flexibility.json")
    return artifact


def train_federated(rounds=5):
    ensure_dirs(); set_seed(); device=_device(); bundle=load_episode_bundle()
    train_idx, val_idx, test_idx = split_indices(bundle.frame)
    val_loader=DataLoader(EpisodeGraphDataset(bundle,val_idx),batch_size=64)
    test_loader=DataLoader(EpisodeGraphDataset(bundle,test_idx),batch_size=64)
    global_model=_new_flex_model(bundle,device)
    centralized_checkpoint=KG_MODEL_DIR/"flexibility.pt"
    if not centralized_checkpoint.exists():
        raise FileNotFoundError(
            "federated KG v2 training requires the newly trained main-data flexibility checkpoint; "
            "run `python run.py kg-train-flexibility` first"
        )
    centralized_payload=torch.load(centralized_checkpoint,map_location=device,weights_only=False)
    global_model.load_state_dict(centralized_payload["state_dict"])
    centralized_sha256=_sha256(centralized_checkpoint)
    flex_weight=_pos_weight(bundle.frame.iloc[train_idx]["Flexible_Label"],device)
    dispatch_weight=_pos_weight(bundle.frame.iloc[train_idx]["Dispatchable_Flexible_Label"],device)
    history=[]; best_state=None; best_key=None; best_thresholds=(0.5,0.5)
    for round_index in range(1,rounds+1):
        states=[]; losses={}
        for scenario in SCENARIOS:
            idx=train_idx[bundle.frame.iloc[train_idx]["Scenario"].to_numpy()==scenario]
            local=_new_flex_model(bundle,device); local.load_state_dict(global_model.state_dict())
            optimizer=torch.optim.Adam(local.parameters(),lr=1e-3)
            loss=_train_flex_epoch(local,DataLoader(EpisodeGraphDataset(bundle,idx),batch_size=64,shuffle=True),optimizer,device,flex_weight,dispatch_weight)
            states.append(({key:value.detach().cpu() for key,value in local.state_dict().items()},float(len(idx))))
            losses[scenario]=loss
        global_model.load_state_dict(state_dict_weighted_average(states))
        thresholds=_thresholds(_collect_flex(global_model,val_loader,device))
        metrics=_flex_metrics(global_model,val_loader,device,thresholds)
        key=(metrics["dispatchable_recall"],-metrics["false_dispatch_rate"],metrics["dispatchable_f1"],metrics["margin_r2"])
        history.append({"round":round_index,"client_losses":losses,"val":metrics})
        if best_key is None or key>best_key:
            best_key=key; best_thresholds=thresholds; best_state=copy.deepcopy(global_model.state_dict())
    if best_state is not None: global_model.load_state_dict(best_state)
    val_metrics=_flex_metrics(global_model,val_loader,device,best_thresholds)
    test_metrics=_flex_metrics(global_model,test_loader,device,best_thresholds)
    gate=model_quality_gate(val_metrics)
    client_scores={}
    for scenario in SCENARIOS:
        idx=val_idx[bundle.frame.iloc[val_idx]["Scenario"].to_numpy()==scenario]
        metrics=_flex_metrics(global_model,DataLoader(EpisodeGraphDataset(bundle,idx),batch_size=64),device,best_thresholds)
        client_scores[f"VPP_{scenario}"]=round(0.4*metrics["dispatchable_recall"]+0.3*metrics["dispatchable_f1"]+0.3*max(0,1-metrics["margin_mae"]),4)
    manifest={
        "schema_version":KG_SCHEMA_VERSION,"model_type":"FederatedHeteroTemporalKGModel","rounds":rounds,
        "local_epochs":1,"fit_days":list(TRAIN_DAYS),
        "initialization":{"type":"kg_v2_main_data_centralized","checkpoint_sha256":centralized_sha256},
        "thresholds":{"flexible":best_thresholds[0],"dispatchable":best_thresholds[1]},
        "val":val_metrics,"test":test_metrics,
        "quality_gate":gate,"client_validation_scores":client_scores,"history":history,"preprocessing":preprocessing_manifest(bundle),
        **_kg_provenance(),
    }
    torch.save({"state_dict":global_model.state_dict(),"manifest":manifest},KG_MODEL_DIR/"federated_flexibility.pt")
    save_json(manifest,KG_METRIC_DIR/"federated_flexibility.json")
    approved=KG_SCORE_DIR/"approved_vpp_scores.json"
    if gate["approved"]:
        save_json(client_scores,approved)
        rejection=KG_SCORE_DIR/"model_rejection.json"
        if rejection.exists(): rejection.unlink()
    else:
        if approved.exists(): approved.unlink()
        save_json({"reason":"federated model did not pass governance quality gate","quality_gate":gate},KG_SCORE_DIR/"model_rejection.json")
    return manifest


def _embedding_loss(model, inputs, *, use_missing_masks: bool):
    masks = {}
    for name, value in inputs.items():
        if use_missing_masks:
            mask = (torch.rand(value.shape[0], device=value.device) > 0.15).float()
            if not bool(mask.any()):
                mask[0] = 1.0
        else:
            mask = torch.ones(value.shape[0], device=value.device)
        masks[name] = mask
    encoded, decoded = model(inputs, masks)
    reconstruction = sum(
        (((decoded[name] - inputs[name]) ** 2).mean(dim=1) * masks[name]).sum()
        / masks[name].sum().clamp_min(1.0)
        for name in model.modalities
    )
    normalized = {name: torch.nn.functional.normalize(value, dim=-1) for name, value in encoded.items()}
    pairs = []
    names = list(model.modalities)
    for left, right in zip(names[:-1], names[1:]):
        present = masks[left] * masks[right]
        similarity = (normalized[left] * normalized[right]).sum(-1)
        pairs.append(((1.0 - similarity) * present).sum() / present.sum().clamp_min(1.0))
    return reconstruction + 0.1 * sum(pairs) / max(len(pairs), 1)


def train_embeddings(epochs=5):
    ensure_dirs(); set_seed(); device=_device(); bundle=load_episode_bundle(); train_idx,val_idx,_=split_indices(bundle.frame)
    frame=bundle.frame
    event=bundle.numeric.astype(np.float32)
    charger=bundle.temporal.mean(axis=1).astype(np.float32)
    station=np.eye(len(SCENARIOS),dtype=np.float32)[frame["Scenario"].map({v:i for i,v in enumerate(SCENARIOS)}).to_numpy()]
    vehicle_labels,_,_=fit_vehicle_classes(frame)
    vehicle=np.eye(8,dtype=np.float32)[vehicle_labels]
    carbon_factor,carbon_factor_version=_carbon_factor()
    carbon=np.stack([frame["Energy_Actual_kWh"].to_numpy(float),frame["Energy_Actual_kWh"].to_numpy(float)*carbon_factor],axis=1).astype(np.float32)
    arrays={"event":event,"charger":charger,"station_grid":station,"vehicle_class":vehicle,"carbon":carbon}
    input_dims={key:value.shape[1] for key,value in arrays.items()}
    model=MultiModalAutoEncoder(input_dims,64).to(device)
    optimizer=torch.optim.AdamW(model.parameters(),lr=1e-3,weight_decay=1e-4)
    train_loader=DataLoader(TensorDataset(*[torch.tensor(arrays[k][train_idx]) for k in model.modalities]),batch_size=256,shuffle=True)
    val_loader=DataLoader(TensorDataset(*[torch.tensor(arrays[k][val_idx]) for k in model.modalities]),batch_size=256)
    history=[];best=None;best_loss=float("inf");stale=0
    for epoch in range(1,epochs+1):
        model.train();total=0.0;count=0
        for values in train_loader:
            inputs={name:value.to(device) for name,value in zip(model.modalities,values)}
            loss=_embedding_loss(model,inputs,use_missing_masks=True)
            optimizer.zero_grad();loss.backward();optimizer.step();total+=float(loss.detach())*len(values[0]);count+=len(values[0])
        model.eval();val_total=0.0;val_count=0
        with torch.no_grad():
            for values in val_loader:
                inputs={name:value.to(device) for name,value in zip(model.modalities,values)}
                loss=_embedding_loss(model,inputs,use_missing_masks=False)
                val_total+=float(loss)*len(values[0]);val_count+=len(values[0])
        val_loss=val_total/max(val_count,1)
        history.append({"epoch":epoch,"train_loss":total/max(count,1),"val_loss":val_loss})
        if val_loss<best_loss:
            best_loss=val_loss;best=copy.deepcopy(model.state_dict());stale=0
        else:
            stale+=1
            if stale>=2:break
    if best is not None:model.load_state_dict(best)
    manifest={
        "schema_version":KG_SCHEMA_VERSION,"model_type":"MultiModalAutoEncoder","latent_dim":64,
        "modalities":input_dims,"missing_modality_masking":True,"history":history,
        "carbon_factor_version":carbon_factor_version,
        "preprocessing":preprocessing_manifest(bundle),**_kg_provenance(),
    }
    torch.save({"state_dict":model.state_dict(),"input_dims":input_dims,"manifest":manifest},KG_MODEL_DIR/"multimodal_embeddings.pt")
    model.eval()
    with torch.no_grad():
        encoded,_=model({k:torch.tensor(v,dtype=torch.float32,device=device) for k,v in arrays.items()})
    for name,value in encoded.items():np.save(KG_DIR/"embeddings"/f"{name}.npy",value.cpu().numpy().astype(np.float32))
    save_json({"node_ids":[f"Episode_{key}" for key in frame["Episode_Key"]],"schema_version":KG_SCHEMA_VERSION},KG_DIR/"embeddings"/"index.json")
    save_json(manifest,KG_METRIC_DIR/"embeddings.json");return manifest


def _regression_metrics(true,pred):
    return {"mae":float(mean_absolute_error(true,pred)),"rmse":float(np.sqrt(mean_squared_error(true,pred))),"r2":float(r2_score(true.reshape(-1),pred.reshape(-1)))}


def _train_forecast_model(model,bundle,train_loader,val_loader,device,epochs):
    static=torch.tensor(bundle.static,dtype=torch.float32,device=device); edges=torch.tensor(bundle.edge_index,dtype=torch.long,device=device); weights=torch.tensor(bundle.edge_weight,dtype=torch.float32,device=device)
    optimizer=torch.optim.AdamW(model.parameters(),lr=1e-3,weight_decay=1e-4); best=None;best_loss=float("inf");stale=0;history=[]
    for epoch in range(1,epochs+1):
        model.train();total=0;count=0
        for x,y,mask in train_loader:
            x=x.to(device);y=y.to(device);mask=mask.to(device);pred=model(x,static,edges,weights);base=x[:,-1,:,0].unsqueeze(-1)
            loss=change_weighted_loss(pred,y,base,mask);optimizer.zero_grad();loss.backward();torch.nn.utils.clip_grad_norm_(model.parameters(),5);optimizer.step();total+=float(loss.detach())*len(x);count+=len(x)
        model.eval();vl=0;vc=0
        with torch.no_grad():
            for x,y,mask in val_loader:
                x=x.to(device);y=y.to(device);mask=mask.to(device);pred=model(x,static,edges,weights)
                loss=(torch.nn.functional.smooth_l1_loss(pred,y,reduction="none")*mask).sum()/mask.sum().clamp_min(1)
                vl+=float(loss)*len(x);vc+=len(x)
        val=vl/max(vc,1);history.append({"epoch":epoch,"train_loss":total/max(count,1),"val_loss":val})
        if val<best_loss:best_loss=val;best=copy.deepcopy(model.state_dict());stale=0
        else:
            stale+=1
            if stale>=3:break
    if best is not None:model.load_state_dict(best)
    return model,history


def train_forecast(epochs=10):
    ensure_dirs();set_seed();device=_device();bundle=load_forecast_bundle()
    loaders={name:DataLoader(ForecastWindowDataset(bundle,days),batch_size=16,shuffle=name=="train") for name,days in [("train",TRAIN_DAYS),("val",VAL_DAYS),("test",TEST_DAYS)]}
    model=SpatioTemporalGNN(len(bundle.feature_names),bundle.static.shape[1],64,4,3).to(device)
    model,history=_train_forecast_model(model,bundle,loaders["train"],loaders["val"],device,epochs)
    lstm=LSTMBaseline(len(bundle.feature_names),bundle.static.shape[1],64,3).to(device)
    lstm,lstm_history=_train_forecast_model(lstm,bundle,loaders["train"],loaders["val"],device,epochs)
    static=torch.tensor(bundle.static,dtype=torch.float32,device=device);edges=torch.tensor(bundle.edge_index,dtype=torch.long,device=device);weights=torch.tensor(bundle.edge_weight,dtype=torch.float32,device=device)
    preds=[];lstm_preds=[];trues=[];persistence=[];masks=[];model.eval();lstm.eval()
    with torch.no_grad():
        for x,y,mask in loaders["test"]:
            on_device=x.to(device);preds.append(model(on_device,static,edges,weights).cpu().numpy())
            lstm_preds.append(lstm(on_device,static,edges,weights).cpu().numpy());trues.append(y.numpy())
            persistence.append(np.repeat(x[:,-1,:,0:1].numpy(),3,axis=2));masks.append(mask.numpy())
    pred=np.concatenate(preds);lstm_pred=np.concatenate(lstm_preds);true=np.concatenate(trues);persist=np.concatenate(persistence);mask=np.concatenate(masks)>0.5
    power_mean,power_std=float(bundle.mean[0]),float(bundle.std[0]); pred=pred*power_std+power_mean;true=true*power_std+power_mean;persist=persist*power_std+power_mean
    lstm_pred=lstm_pred*power_std+power_mean
    metrics={"stgnn":_regression_metrics(true[mask],pred[mask]),"lstm":_regression_metrics(true[mask],lstm_pred[mask]),"persistence":_regression_metrics(true[mask],persist[mask])}
    manifest={"schema_version":KG_SCHEMA_VERSION,"model_type":"SpatioTemporalGNN","window":12,"horizon":3,"metrics":metrics,"history":history,"lstm_history":lstm_history,"feature_names":bundle.feature_names,"charger_ids":bundle.charger_ids,"normalization":{"mean":bundle.mean.tolist(),"std":bundle.std.tolist()},"availability_masked_loss":True,**_kg_provenance()}
    torch.save({"state_dict":model.state_dict(),"manifest":manifest},KG_MODEL_DIR/"load_forecast.pt")
    torch.save({"state_dict":lstm.state_dict(),"manifest":manifest},KG_MODEL_DIR/"lstm_forecast_baseline.pt")
    save_json(manifest,KG_METRIC_DIR/"load_forecast.json");return manifest


def train_recommender(epochs=5):
    ensure_dirs();set_seed();device=_device();frame=pd.read_csv(KG_DIR/"episode_node_attributes.csv")
    load=(frame["Energy_Actual_kWh"]/(frame["Rated_Power_kW"]*frame["Actual_Stay_h"].clip(lower=.01))).clip(0,1)
    tariff=frame["Avg_Tariff_CNY_per_kWh"].astype(float)
    carbon_factor,carbon_factor_version=_carbon_factor()
    carbon=frame["Energy_Actual_kWh"].astype(float)*carbon_factor
    interference=frame["Human_Interference_Flag"].astype(float).clip(0,1);flex=frame["Flexibility_Score"].astype(float).clip(0,1)
    raw_features=np.stack([load,tariff,carbon,interference,flex],axis=1).astype(np.float32)
    train=frame["Day_ID"].isin(TRAIN_DAYS).to_numpy();val=frame["Day_ID"].isin(VAL_DAYS).to_numpy();test=frame["Day_ID"].isin(TEST_DAYS).to_numpy()
    minimum=raw_features[train].min(axis=0);span=raw_features[train].max(axis=0)-minimum;span[span==0]=1
    features=((raw_features-minimum)/span).astype(np.float32)
    target=-(0.35*features[:,0]+0.25*features[:,1]+0.2*features[:,2]+0.2*features[:,3]-0.1*features[:,4]).astype(np.float32)
    model=RecommendationRanker().to(device);optimizer=torch.optim.Adam(model.parameters(),lr=1e-3)
    loader=DataLoader(TensorDataset(torch.tensor(features[train]),torch.tensor(target[train])),batch_size=128,shuffle=True);history=[];best=None;best_loss=float("inf");stale=0
    for epoch in range(1,epochs+1):
        total=0;count=0
        for x,y in loader:
            x=x.to(device);y=y.to(device);pred=model(x);loss=torch.nn.functional.mse_loss(pred,y);optimizer.zero_grad();loss.backward();optimizer.step();total+=float(loss.detach())*len(x);count+=len(x)
        model.eval()
        with torch.no_grad():val_loss=float(torch.nn.functional.mse_loss(model(torch.tensor(features[val],device=device)),torch.tensor(target[val],device=device)))
        history.append({"epoch":epoch,"train_loss":total/max(count,1),"val_loss":val_loss})
        if val_loss<best_loss:best_loss=val_loss;best=copy.deepcopy(model.state_dict());stale=0
        else:
            stale+=1
            if stale>=2:break
        model.train()
    if best is not None:model.load_state_dict(best)
    candidates=frame.loc[test,["Scenario","Charger_ID"]].copy()
    candidates[["load_rate","tariff","carbon","interference","flexibility"]]=features[test]
    grouped=candidates.groupby(["Scenario","Charger_ID"],as_index=False).mean(numeric_only=True)
    with torch.no_grad():grouped["score"]=model(torch.tensor(grouped[["load_rate","tariff","carbon","interference","flexibility"]].to_numpy(np.float32),device=device)).cpu().numpy()
    top=grouped.sort_values(["Scenario","score"],ascending=[True,False]).groupby("Scenario").head(5).to_dict("records")
    manifest={"schema_version":KG_SCHEMA_VERSION,"model_type":"RecommendationRanker","features":["load_rate","tariff","carbon","interference","flexibility"],"feature_scaler":{"minimum":minimum.tolist(),"scale":span.tolist()},"carbon_factor_version":carbon_factor_version,"history":history,"test_top_k":top,**_kg_provenance()}
    torch.save({"state_dict":model.state_dict(),"manifest":manifest},KG_MODEL_DIR/"recommender.pt");save_json(manifest,KG_METRIC_DIR/"recommender.json");return manifest


def train_all():
    return {"embeddings":train_embeddings(),"flexibility":train_flexibility(),"forecast":train_forecast(),"recommender":train_recommender(),"federated":train_federated()}
