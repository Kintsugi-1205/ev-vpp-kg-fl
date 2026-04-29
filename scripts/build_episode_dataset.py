"""Build episode-level EV-VPP samples from raw charging traces.

The feature and label definitions follow sections 3 through 4.6 of
read_md/EV-VPP知识图谱灵活性预测实施方案.md.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
import pandas as pd


PROJECT_ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = PROJECT_ROOT / "data" / "raw"
EPISODE_DIR = PROJECT_ROOT / "data" / "episode"

ETA = 0.95
T_SAFETY_H = 0.25
FLEX_THRESHOLD_H = 0.25

REQUIRED_COLS = [
    "Episode_ID",
    "Charger_ID",
    "TimeOfDay_s",
    "Battery_Capacity_kWh",
    "Voltage_V",
    "Current_A",
    "Power_kW",
    "SOC_percent",
    "Rated_Power_kW",
    "Charger_Type_Code",
    "Target_SOC_percent",
    "Planned_Stay_h",
    "Actual_Stay_h",
    "Parking_Grace_h",
    "Tariff_CNY_per_kWh",
    "DayType_Code",
    "Weather_Code",
    "Holiday_Flag",
    "Human_Interference_Flag",
    "Departure_Code",
    "Overstay_s",
    "Charger_Voltage_Class_V",
]

SCENARIOS = {
    "Commercial": "Commercial_Zone",
    "Highway": "Highway_Zone",
    "Office": "Office_Zone",
    "Residential": "Residential_Zone",
}

RAW_FILE_PATTERN = re.compile(r"EV_Dataset_(?P<scenario>Commercial|Highway|Office|Residential)_D(?P<day>\d{2})\.csv$")


def tariff_period(hour: float) -> str:
    hour = hour % 24
    if 0 <= hour < 6:
        return "valley"
    if 6 <= hour < 8:
        return "shoulder"
    if 8 <= hour < 11:
        return "peak"
    if 11 <= hour < 18:
        return "flat"
    if 18 <= hour < 21:
        return "peak"
    if 21 <= hour < 22:
        return "flat"
    return "valley"


def validate_columns(df: pd.DataFrame, source_name: str) -> None:
    missing = [col for col in REQUIRED_COLS if col not in df.columns]
    if missing:
        raise ValueError(f"{source_name} 缺失字段: {missing}")


def clean_raw(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    before = len(df)

    df["Power_kW"] = df["Power_kW"].abs()
    df["Current_A"] = df["Current_A"].abs()

    df = df[df["Battery_Capacity_kWh"] > 0]
    df = df[df["Rated_Power_kW"] > 0]
    df = df[(df["SOC_percent"] >= 0) & (df["SOC_percent"] <= 100)]
    df = df[(df["Target_SOC_percent"] >= 0) & (df["Target_SOC_percent"] <= 100)]
    df = df[df["Actual_Stay_h"] > 0]
    df = df[df["Planned_Stay_h"] > 0]
    df = df[~((df["Voltage_V"] == 0) & (df["Power_kW"] == 0) & (df["SOC_percent"].isna()))]

    df.attrs["dropped_rows"] = before - len(df)
    return df


def integrate_energy(group: pd.DataFrame) -> float:
    group = group.sort_values("TimeOfDay_s")
    dt_h = group["TimeOfDay_s"].diff().fillna(0) / 3600
    return float((group["Power_kW"] * dt_h).sum())


def parse_raw_filename(raw_path: Path) -> tuple[str, str, int]:
    match = RAW_FILE_PATTERN.match(raw_path.name)
    if not match:
        raise ValueError(f"原始数据文件名不符合 EV_Dataset_<Scenario>_Dxx.csv: {raw_path.name}")
    scenario = match.group("scenario")
    day_id = int(match.group("day"))
    return scenario, SCENARIOS[scenario], day_id


def build_episode_frame(raw_path: Path) -> tuple[pd.DataFrame, dict[str, object]]:
    scenario, zone_id, day_id = parse_raw_filename(raw_path)
    df = pd.read_csv(raw_path)
    validate_columns(df, raw_path.name)
    df["Day_ID"] = day_id

    raw_rows = len(df)
    raw_episodes = int(df["Episode_ID"].nunique())
    df = clean_raw(df)
    dropped_rows = int(df.attrs.get("dropped_rows", 0))

    sorted_df = df.sort_values(["Episode_ID", "TimeOfDay_s"])
    episode_df = (
        sorted_df.groupby("Episode_ID")
        .agg(
            Day_ID=("Day_ID", "first"),
            Charger_ID=("Charger_ID", "first"),
            Start_Time_s=("TimeOfDay_s", "min"),
            End_Time_s=("TimeOfDay_s", "max"),
            Battery_Capacity_kWh=("Battery_Capacity_kWh", "first"),
            Initial_SOC_percent=("SOC_percent", "first"),
            Final_SOC_percent=("SOC_percent", "last"),
            Rated_Power_kW=("Rated_Power_kW", "first"),
            Charger_Type_Code=("Charger_Type_Code", "first"),
            Target_SOC_percent=("Target_SOC_percent", "first"),
            Planned_Stay_h=("Planned_Stay_h", "first"),
            Actual_Stay_h=("Actual_Stay_h", "first"),
            Parking_Grace_h=("Parking_Grace_h", "first"),
            Avg_Tariff_CNY_per_kWh=("Tariff_CNY_per_kWh", "mean"),
            DayType_Code=("DayType_Code", "first"),
            Weather_Code=("Weather_Code", "first"),
            Holiday_Flag=("Holiday_Flag", "first"),
            Human_Interference_Flag=("Human_Interference_Flag", "first"),
            Departure_Code=("Departure_Code", "first"),
            Overstay_s=("Overstay_s", "first"),
            Charger_Voltage_Class_V=("Charger_Voltage_Class_V", "first"),
            Sample_Count=("TimeOfDay_s", "size"),
        )
        .reset_index()
    )

    energy_df = (
        sorted_df.groupby("Episode_ID")
        .apply(integrate_energy, include_groups=False)
        .reset_index(name="Energy_Actual_kWh")
    )
    episode_df = episode_df.merge(energy_df, on="Episode_ID", how="left")

    episode_df.insert(
        0,
        "Episode_Key",
        scenario + "_D" + episode_df["Day_ID"].astype(int).astype(str).str.zfill(2) + "_" + episode_df["Episode_ID"].astype(str),
    )
    episode_df.insert(1, "Scenario", scenario)

    episode_df["Start_Hour"] = (episode_df["Start_Time_s"] % 86400) / 3600
    episode_df["End_Hour"] = (episode_df["End_Time_s"] % 86400) / 3600
    episode_df["Start_15min_Slot"] = ((episode_df["Start_Time_s"] // 900).astype(int) % 96).astype(int)
    episode_df["Tariff_Period"] = episode_df["Start_Hour"].apply(tariff_period)
    episode_df["Zone_ID"] = zone_id

    episode_df["SOC_Gap_percent"] = (
        episode_df["Target_SOC_percent"] - episode_df["Initial_SOC_percent"]
    ).clip(lower=0)
    episode_df["Energy_Need_kWh"] = (
        episode_df["Battery_Capacity_kWh"] * episode_df["SOC_Gap_percent"] / 100
    )
    episode_df["Required_Charge_Time_h"] = episode_df["Energy_Need_kWh"] / (
        episode_df["Rated_Power_kW"] * ETA
    )
    episode_df["Flex_Margin_h"] = (
        episode_df["Actual_Stay_h"] - episode_df["Required_Charge_Time_h"] - T_SAFETY_H
    )
    episode_df["Flexible_Label"] = (
        episode_df["Flex_Margin_h"] >= FLEX_THRESHOLD_H
    ).astype(int)
    episode_df["Overstay_h"] = episode_df["Overstay_s"] / 3600
    episode_df["Dispatchable_Flexible_Label"] = (
        (episode_df["Flex_Margin_h"] >= FLEX_THRESHOLD_H)
        & (episode_df["Human_Interference_Flag"] == 0)
        & (episode_df["Overstay_h"] >= FLEX_THRESHOLD_H)
    ).astype(int)

    # Soft score follows the optional form in section 3.6 with conservative
    # default coefficients because the document does not calibrate a/b/c.
    linear_score = episode_df["Flex_Margin_h"] + episode_df["Overstay_h"] - (
        2.0 * episode_df["Human_Interference_Flag"]
    )
    episode_df["Flexibility_Score"] = 1.0 / (1.0 + np.exp(-linear_score))

    cols = [
        "Episode_Key",
        "Scenario",
        "Day_ID",
        "Episode_ID",
        "Charger_ID",
        "Zone_ID",
        "Start_Hour",
        "End_Hour",
        "Start_15min_Slot",
        "Tariff_Period",
        "Battery_Capacity_kWh",
        "Initial_SOC_percent",
        "Final_SOC_percent",
        "Target_SOC_percent",
        "SOC_Gap_percent",
        "Rated_Power_kW",
        "Charger_Type_Code",
        "Charger_Voltage_Class_V",
        "Planned_Stay_h",
        "Actual_Stay_h",
        "Parking_Grace_h",
        "Avg_Tariff_CNY_per_kWh",
        "DayType_Code",
        "Weather_Code",
        "Holiday_Flag",
        "Human_Interference_Flag",
        "Overstay_s",
        "Overstay_h",
        "Energy_Actual_kWh",
        "Energy_Need_kWh",
        "Required_Charge_Time_h",
        "Flex_Margin_h",
        "Flexible_Label",
        "Dispatchable_Flexible_Label",
        "Flexibility_Score",
    ]
    episode_df = episode_df[cols]

    summary = {
        "source_file": raw_path.name,
        "scenario": scenario,
        "day_id": day_id,
        "raw_rows": raw_rows,
        "clean_rows": len(df),
        "dropped_rows": dropped_rows,
        "raw_episodes": raw_episodes,
        "episode_samples": len(episode_df),
        "flexible_samples": int(episode_df["Flexible_Label"].sum()),
        "dispatchable_flexible_samples": int(episode_df["Dispatchable_Flexible_Label"].sum()),
        "mean_flex_margin_h": float(episode_df["Flex_Margin_h"].mean()),
    }
    return episode_df, summary


def main() -> None:
    EPISODE_DIR.mkdir(parents=True, exist_ok=True)
    for stale_path in EPISODE_DIR.glob("episode_*.csv"):
        stale_path.unlink()

    frames = []
    summaries = []
    raw_files = sorted(RAW_DIR.glob("EV_Dataset_*_D*.csv"))
    if not raw_files:
        raise FileNotFoundError(f"No 10-day raw files found in {RAW_DIR}")

    for raw_path in raw_files:
        episode_df, summary = build_episode_frame(raw_path)
        frames.append(episode_df)
        summaries.append(summary)

        scenario = str(summary["scenario"])
        day_id = int(summary["day_id"])
        output_path = EPISODE_DIR / f"episode_{scenario.lower()}_d{day_id:02d}.csv"
        episode_df.to_csv(output_path, index=False, encoding="utf-8")
        print(f"Wrote {output_path.relative_to(PROJECT_ROOT)} ({len(episode_df)} episodes)")

    combined = pd.concat(frames, ignore_index=True)
    combined_path = EPISODE_DIR / "episode_all.csv"
    combined.to_csv(combined_path, index=False, encoding="utf-8")
    print(f"Wrote {combined_path.relative_to(PROJECT_ROOT)} ({len(combined)} episodes)")

    for scenario, group in combined.groupby("Scenario", sort=True):
        scenario_path = EPISODE_DIR / f"episode_{scenario.lower()}.csv"
        group.to_csv(scenario_path, index=False, encoding="utf-8")
        print(f"Wrote {scenario_path.relative_to(PROJECT_ROOT)} ({len(group)} episodes)")

    summary_path = EPISODE_DIR / "episode_summary.json"
    summary_payload = {
        "constants": {
            "eta": ETA,
            "t_safety_h": T_SAFETY_H,
            "flex_threshold_h": FLEX_THRESHOLD_H,
        },
        "outputs": sorted(str(path.relative_to(PROJECT_ROOT)) for path in EPISODE_DIR.glob("episode_*.csv")),
        "summaries": summaries,
        "combined": {
            "episode_samples": int(len(combined)),
            "flexible_samples": int(combined["Flexible_Label"].sum()),
            "dispatchable_flexible_samples": int(combined["Dispatchable_Flexible_Label"].sum()),
            "mean_flex_margin_h": float(combined["Flex_Margin_h"].mean()),
        },
    }
    summary_path.write_text(
        json.dumps(summary_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"Wrote {summary_path.relative_to(PROJECT_ROOT)}")


if __name__ == "__main__":
    main()
