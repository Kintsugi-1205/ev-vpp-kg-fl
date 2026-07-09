from __future__ import annotations

import pandas as pd

from ev_vpp.data_pipeline.kg_builder import build_episode_attributes, build_graph
from ev_vpp.data_pipeline.schema import KG_NODE_TYPES


def test_kg_contains_required_types_and_episode_edges():
    frame = pd.DataFrame(
        [
            {
                "Episode_Key": "Office_D01_1",
                "Scenario": "Office",
                "Day_ID": 1,
                "Charger_ID": 1,
                "Zone_ID": "Office_Zone",
                "Start_Hour": 9.0,
                "Tariff_Period": "peak",
                "Charger_Type_Code": 1,
                "Initial_SOC_percent": 40,
                "Weather_Code": 1,
                "DayType_Code": 1,
                "Flexible_Label": 1,
                "Battery_Capacity_kWh": 60,
                "Final_SOC_percent": 80,
                "Target_SOC_percent": 80,
                "SOC_Gap_percent": 40,
                "Rated_Power_kW": 7,
                "Planned_Stay_h": 8,
                "Actual_Stay_h": 8,
                "Parking_Grace_h": 8,
                "Overstay_h": 1,
                "Energy_Need_kWh": 24,
                "Required_Charge_Time_h": 3.61,
                "Flex_Margin_h": 4.14,
                "Dispatchable_Flexible_Label": 1,
                "Discharge_Energy_Cap_kWh": 30,
                "V2G_Available_Energy_kWh": 27.5,
                "Human_Interference_Flag": 0,
            }
        ]
    )
    nodes, edges, _ = build_graph(frame)
    attrs = build_episode_attributes(frame)

    assert set(KG_NODE_TYPES).issuperset(set(nodes["node_type"].unique()))
    assert len(edges[edges["source"].str.startswith("Episode_")]) >= 10
    assert attrs.loc[0, "V2G_Available_Energy_kWh"] == 27.5
    assert "Departure_Code" not in attrs.columns
