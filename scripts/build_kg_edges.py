"""Build knowledge-graph triples and edge tables from episode-level samples.

The graph schema follows sections 5 and 6 of the training plan, with one
project-specific adjustment: DepartureBehavior edges are omitted because the
episode dataset intentionally removes Departure_Code.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd


PROJECT_ROOT = Path(__file__).resolve().parents[1]
EPISODE_PATH = PROJECT_ROOT / "data" / "episode" / "episode_all.csv"
KG_DIR = PROJECT_ROOT / "data" / "kg"

SOC_MIN = 30
ETA = 0.95

CHARGER_TYPE_NAMES = {
    1: "Slow",
    2: "Fast",
    3: "UltraFast",
}

DAY_TYPE_NAMES = {
    1: "Weekday",
    2: "Weekend",
}


def node_id(raw: object) -> str:
    return str(raw).replace(" ", "_")


def episode_node(row: pd.Series) -> str:
    return f"Episode_{node_id(row['Episode_Key'])}"


def charger_node(row: pd.Series) -> str:
    return f"Charger_{node_id(row['Scenario'])}_{int(row['Charger_ID']):02d}"


def time_slot_node(row: pd.Series) -> str:
    return f"TimeSlot_{int(row['Start_Hour']) % 24:02d}"


def tariff_node(row: pd.Series) -> str:
    return f"TariffPeriod_{node_id(row['Tariff_Period']).capitalize()}"


def charger_type_node(row: pd.Series) -> str:
    code = int(row["Charger_Type_Code"])
    return f"ChargerType_{CHARGER_TYPE_NAMES.get(code, code)}"


def soc_level(soc: float) -> str:
    if soc < 30:
        return "VeryLow"
    if soc < 50:
        return "Low"
    if soc < 70:
        return "Medium"
    return "High"


def soc_level_node(row: pd.Series) -> str:
    return f"SOCLevel_{soc_level(float(row['Initial_SOC_percent']))}"


def weather_node(row: pd.Series) -> str:
    return f"Weather_{int(row['Weather_Code'])}"


def day_type_node(row: pd.Series) -> str:
    code = int(row["DayType_Code"])
    return f"DayType_{DAY_TYPE_NAMES.get(code, code)}"


def day_node(row: pd.Series) -> str:
    return f"Day_{int(row['Day_ID']):02d}"


def flexibility_node(row: pd.Series) -> str:
    label = "Flexible" if int(row["Flexible_Label"]) == 1 else "NonFlexible"
    return f"FlexibilityClass_{label}"


def add_node(nodes: dict[str, dict[str, object]], node: str, node_type: str, **attrs: object) -> None:
    if node not in nodes:
        nodes[node] = {"node_id": node, "node_type": node_type, **attrs}


def add_edge(
    edges: list[dict[str, object]],
    nodes: dict[str, dict[str, object]],
    source: str,
    relation: str,
    target: str,
    source_type: str,
    target_type: str,
    scenario: str | None = None,
) -> None:
    edge_id = f"E{len(edges) + 1:07d}"
    edges.append(
        {
            "edge_id": edge_id,
            "source": source,
            "relation": relation,
            "target": target,
            "source_type": source_type,
            "target_type": target_type,
            "scenario": scenario or "",
        }
    )


def build_graph(episode_df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    nodes: dict[str, dict[str, object]] = {}
    edges: list[dict[str, object]] = []

    for _, row in episode_df.iterrows():
        ep = episode_node(row)
        charger = charger_node(row)
        zone = node_id(row["Zone_ID"])
        timeslot = time_slot_node(row)
        tariff = tariff_node(row)
        ctype = charger_type_node(row)
        soc = soc_level_node(row)
        weather = weather_node(row)
        daytype = day_type_node(row)
        day = day_node(row)
        flex = flexibility_node(row)
        scenario = str(row["Scenario"])

        add_node(nodes, ep, "Episode", scenario=scenario, episode_key=row["Episode_Key"], day_id=int(row["Day_ID"]))
        add_node(nodes, charger, "Charger", scenario=scenario, charger_id=int(row["Charger_ID"]))
        add_node(nodes, zone, "Zone", scenario=scenario)
        add_node(nodes, timeslot, "TimeSlot", hour=int(row["Start_Hour"]) % 24)
        add_node(nodes, tariff, "TariffPeriod", tariff_period=row["Tariff_Period"])
        add_node(nodes, ctype, "ChargerType", charger_type_code=int(row["Charger_Type_Code"]))
        add_node(nodes, soc, "SOCLevel", soc_level=soc.replace("SOCLevel_", ""))
        add_node(nodes, weather, "Weather", weather_code=int(row["Weather_Code"]))
        add_node(nodes, daytype, "DayType", day_type_code=int(row["DayType_Code"]))
        add_node(nodes, day, "Day", day_id=int(row["Day_ID"]))
        add_node(
            nodes,
            flex,
            "FlexibilityClass",
            flexible_label=int(row["Flexible_Label"]),
        )

        add_edge(edges, nodes, ep, "uses_charger", charger, "Episode", "Charger", scenario)
        add_edge(edges, nodes, ep, "located_in", zone, "Episode", "Zone", scenario)
        add_edge(edges, nodes, charger, "located_in", zone, "Charger", "Zone", scenario)
        add_edge(edges, nodes, ep, "occurs_on", day, "Episode", "Day", scenario)
        add_edge(edges, nodes, ep, "occurs_at", timeslot, "Episode", "TimeSlot", scenario)
        add_edge(edges, nodes, ep, "has_tariff_period", tariff, "Episode", "TariffPeriod", scenario)
        add_edge(edges, nodes, ep, "has_charger_type", ctype, "Episode", "ChargerType", scenario)
        add_edge(edges, nodes, ep, "has_initial_soc_level", soc, "Episode", "SOCLevel", scenario)
        add_edge(edges, nodes, ep, "has_weather", weather, "Episode", "Weather", scenario)
        add_edge(edges, nodes, ep, "has_day_type", daytype, "Episode", "DayType", scenario)
        add_edge(edges, nodes, ep, "has_flexibility_class", flex, "Episode", "FlexibilityClass", scenario)

    node_df = pd.DataFrame(nodes.values()).sort_values(["node_type", "node_id"]).reset_index(drop=True)
    edge_df = pd.DataFrame(edges)
    triple_df = edge_df[["source", "relation", "target"]].copy()
    return node_df, edge_df, triple_df


def build_episode_attributes(episode_df: pd.DataFrame) -> pd.DataFrame:
    attrs = episode_df.copy()
    attrs.insert(0, "node_id", attrs.apply(episode_node, axis=1))
    attrs["Discharge_Energy_Cap_kWh"] = (
        attrs["Battery_Capacity_kWh"] * (attrs["Final_SOC_percent"] - SOC_MIN).clip(lower=0) / 100
    )
    attrs["V2G_Available_Energy_kWh"] = attrs.apply(
        lambda row: max(
            0,
            min(
                row["Discharge_Energy_Cap_kWh"],
                row["Flex_Margin_h"] * row["Rated_Power_kW"] * ETA,
            ),
        ),
        axis=1,
    )

    columns = [
        "node_id",
        "Episode_Key",
        "Scenario",
        "Day_ID",
        "Battery_Capacity_kWh",
        "Initial_SOC_percent",
        "Final_SOC_percent",
        "Target_SOC_percent",
        "SOC_Gap_percent",
        "Rated_Power_kW",
        "Planned_Stay_h",
        "Actual_Stay_h",
        "Parking_Grace_h",
        "Overstay_h",
        "Energy_Need_kWh",
        "Required_Charge_Time_h",
        "Flex_Margin_h",
        "Flexible_Label",
        "Dispatchable_Flexible_Label",
        "Discharge_Energy_Cap_kWh",
        "V2G_Available_Energy_kWh",
        "Human_Interference_Flag",
    ]
    return attrs[columns]


def write_schema() -> None:
    schema = {
        "node_types": [
            "Episode",
            "Charger",
            "Zone",
            "TimeSlot",
            "TariffPeriod",
            "ChargerType",
            "SOCLevel",
            "Weather",
            "DayType",
            "Day",
            "FlexibilityClass",
        ],
        "edge_types": [
            {"source_type": "Episode", "relation": "uses_charger", "target_type": "Charger"},
            {"source_type": "Episode", "relation": "located_in", "target_type": "Zone"},
            {"source_type": "Charger", "relation": "located_in", "target_type": "Zone"},
            {"source_type": "Episode", "relation": "occurs_on", "target_type": "Day"},
            {"source_type": "Episode", "relation": "occurs_at", "target_type": "TimeSlot"},
            {"source_type": "Episode", "relation": "has_tariff_period", "target_type": "TariffPeriod"},
            {"source_type": "Episode", "relation": "has_charger_type", "target_type": "ChargerType"},
            {"source_type": "Episode", "relation": "has_initial_soc_level", "target_type": "SOCLevel"},
            {"source_type": "Episode", "relation": "has_weather", "target_type": "Weather"},
            {"source_type": "Episode", "relation": "has_day_type", "target_type": "DayType"},
            {"source_type": "Episode", "relation": "has_flexibility_class", "target_type": "FlexibilityClass"},
        ],
        "omitted_from_document": [
            {
                "relation": "has_departure_behavior",
                "reason": "Departure_Code was removed from the episode dataset.",
            }
        ],
        "triple_columns": ["source", "relation", "target"],
        "edge_columns": ["edge_id", "source", "relation", "target", "source_type", "target_type", "scenario"],
    }
    (KG_DIR / "kg_schema.json").write_text(
        json.dumps(schema, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def main() -> None:
    KG_DIR.mkdir(parents=True, exist_ok=True)
    episode_df = pd.read_csv(EPISODE_PATH)

    node_df, edge_df, triple_df = build_graph(episode_df)
    episode_attr_df = build_episode_attributes(episode_df)

    node_df.to_csv(KG_DIR / "nodes.csv", index=False, encoding="utf-8")
    edge_df.to_csv(KG_DIR / "edges.csv", index=False, encoding="utf-8")
    triple_df.to_csv(KG_DIR / "triples.csv", index=False, encoding="utf-8")
    episode_attr_df.to_csv(KG_DIR / "episode_node_attributes.csv", index=False, encoding="utf-8")
    write_schema()

    summary = {
        "episodes": int(len(episode_df)),
        "nodes": int(len(node_df)),
        "edges": int(len(edge_df)),
        "triples": int(len(triple_df)),
        "edge_relation_counts": edge_df["relation"].value_counts().sort_index().to_dict(),
        "node_type_counts": node_df["node_type"].value_counts().sort_index().to_dict(),
    }
    (KG_DIR / "kg_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"Wrote {KG_DIR.relative_to(PROJECT_ROOT)}")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
