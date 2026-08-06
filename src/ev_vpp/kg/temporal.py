"""Build five-minute charger panels and train-only correlation edges."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd

from ev_vpp.kg.schema import KG_SCHEMA_VERSION, SCENARIOS, TRAIN_DAYS, stable_id
from ev_vpp.paths import KG_DIR, RAW_DIR


RAW_PATTERN = re.compile(r"EV_Dataset_(?P<scenario>Commercial|Highway|Office|Residential)_D(?P<day>\d{2})\.csv")
TEMPORAL_COLUMNS = [
    "Scenario", "Day_ID", "Time_Bin", "Charger_ID", "Power_kW", "Occupied",
    "SOC_percent", "Tariff_CNY_per_kWh", "Weather_Code", "Human_Interference_Flag",
    "Energy_kWh", "Available",
]


def source_hashes() -> dict[str, str]:
    result = {}
    for path in sorted(RAW_DIR.glob("EV_Dataset_*_D*.csv")):
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        result[path.name] = digest.hexdigest()
    return result


def aggregate_raw_file(path: Path, interval_s: int = 300) -> pd.DataFrame:
    match = RAW_PATTERN.fullmatch(path.name)
    if match is None:
        raise ValueError(f"unsupported raw filename: {path.name}")
    scenario, day = match.group("scenario"), int(match.group("day"))
    columns = [
        "Charger_ID", "TimeOfDay_s", "Power_kW", "SOC_percent", "Tariff_CNY_per_kWh",
        "Weather_Code", "Human_Interference_Flag",
    ]
    frame = pd.read_csv(path, usecols=columns)
    frame["Time_Bin"] = (frame["TimeOfDay_s"] // interval_s).astype(int).clip(0, 287)
    frame["Energy_kWh"] = frame["Power_kW"].abs() / 3600.0
    frame["Occupied"] = (frame["Power_kW"].abs() > 1e-6).astype(float)
    grouped = frame.groupby(["Time_Bin", "Charger_ID"], as_index=False).agg(
        Power_kW=("Power_kW", "mean"),
        Occupied=("Occupied", "max"),
        SOC_percent=("SOC_percent", "mean"),
        Tariff_CNY_per_kWh=("Tariff_CNY_per_kWh", "mean"),
        Weather_Code=("Weather_Code", "max"),
        Human_Interference_Flag=("Human_Interference_Flag", "max"),
        Energy_kWh=("Energy_kWh", "sum"),
    )
    grouped.insert(0, "Day_ID", day)
    grouped.insert(0, "Scenario", scenario)
    grouped["Available"] = 1.0
    return grouped[TEMPORAL_COLUMNS]


def build_correlation_edges(temporal: pd.DataFrame, top_k: int = 5, minimum: float = 0.3) -> pd.DataFrame:
    rows: list[dict[str, object]] = []
    train = temporal[temporal["Day_ID"].isin(TRAIN_DAYS)].copy()
    for scenario in SCENARIOS:
        subset = train[train["Scenario"] == scenario]
        index = [subset["Day_ID"], subset["Time_Bin"]]
        power = subset.pivot_table(index=index, columns="Charger_ID", values="Power_kW", aggfunc="mean", fill_value=0)
        occupied = subset.pivot_table(index=index, columns="Charger_ID", values="Occupied", aggfunc="max", fill_value=0)
        chargers = sorted(set(power.columns) | set(occupied.columns))
        power = power.reindex(columns=chargers, fill_value=0)
        occupied = occupied.reindex(columns=chargers, fill_value=0)
        p_corr = power.corr().fillna(0.0)
        o_corr = occupied.corr().fillna(0.0)
        selected: dict[tuple[int, int], tuple[float, float]] = {}
        for source in chargers:
            candidates = []
            for target in chargers:
                if source == target:
                    continue
                signed = 0.7 * float(p_corr.loc[source, target]) + 0.3 * float(o_corr.loc[source, target])
                score = 0.7 * abs(float(p_corr.loc[source, target])) + 0.3 * abs(float(o_corr.loc[source, target]))
                if score >= minimum:
                    candidates.append((score, signed, int(target)))
            for score, signed, target in sorted(candidates, reverse=True)[:top_k]:
                key = tuple(sorted((int(source), target)))
                if key not in selected or score > selected[key][0]:
                    selected[key] = (score, signed)
        for (source, target), (score, signed) in sorted(selected.items()):
            rows.append({
                "edge_id": stable_id("Correlation", scenario, source, target),
                "source": stable_id("Charger", scenario, f"{source:02d}"),
                "relation": "correlated_with",
                "target": stable_id("Charger", scenario, f"{target:02d}"),
                "weight": round(score, 6),
                "confidence": round(score, 6),
                "provenance": "train_days_D01_D10",
                "version": KG_SCHEMA_VERSION,
                "attributes_json": json.dumps({"signed_correlation": round(signed, 6)}, sort_keys=True),
            })
    return pd.DataFrame(rows)


def build_temporal_assets() -> tuple[pd.DataFrame, pd.DataFrame, dict[str, str]]:
    raw_files = sorted(RAW_DIR.glob("EV_Dataset_*_D*.csv"))
    if len(raw_files) != 56:
        raise ValueError(f"expected 56 raw daily files, found {len(raw_files)}")
    frames = [aggregate_raw_file(path) for path in raw_files]
    temporal = pd.concat(frames, ignore_index=True).sort_values(["Scenario", "Day_ID", "Time_Bin", "Charger_ID"])
    correlations = build_correlation_edges(temporal)
    hashes = source_hashes()
    KG_DIR.mkdir(parents=True, exist_ok=True)
    temporal.to_csv(KG_DIR / "temporal_5min.csv", index=False)
    correlations.to_csv(KG_DIR / "correlation_edges.csv", index=False)
    (KG_DIR / "source_hashes.json").write_text(json.dumps(hashes, indent=2, sort_keys=True), encoding="utf-8")
    return temporal, correlations, hashes

