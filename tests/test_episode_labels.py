from __future__ import annotations

import pandas as pd

from ev_vpp.data_pipeline.episodes import build_episode_frame


def test_episode_labels_and_v2g_public_field(tmp_path):
    raw_path = tmp_path / "EV_Dataset_Office_D01.csv"
    rows = [
        {
            "Episode_ID": 1,
            "Charger_ID": 1,
            "TimeOfDay_s": t,
            "Battery_Capacity_kWh": 60,
            "Voltage_V": 220,
            "Current_A": 10,
            "Power_kW": 7,
            "SOC_percent": soc,
            "Rated_Power_kW": 7,
            "Charger_Type_Code": 1,
            "Target_SOC_percent": 80,
            "Planned_Stay_h": 8,
            "Actual_Stay_h": 8,
            "Parking_Grace_h": 8,
            "Tariff_CNY_per_kWh": 1.2,
            "DayType_Code": 1,
            "Weather_Code": 1,
            "Holiday_Flag": 0,
            "Human_Interference_Flag": 0,
            "Departure_Code": 2,
            "Overstay_s": 3600,
            "Charger_Voltage_Class_V": 220,
        }
        for t, soc in [(0, 40), (3600, 50), (7200, 60)]
    ]
    pd.DataFrame(rows).to_csv(raw_path, index=False)

    episode, _ = build_episode_frame(raw_path)

    assert "Departure_Code" not in episode.columns
    assert "V2G_Available_Energy_kWh" in episode.columns
    assert episode.loc[0, "Flex_Margin_h"] > 0.25
    assert episode.loc[0, "Flexible_Label"] == 1
    assert episode.loc[0, "Dispatchable_Flexible_Label"] == 1
