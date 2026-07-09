"""Stable EV-VPP data and graph schema constants."""

from __future__ import annotations

ETA = 0.95
T_SAFETY_H = 0.25
FLEX_THRESHOLD_H = 0.25
SOC_MIN_FOR_V2G = 30

PUBLIC_EPISODE_COLUMNS = [
    "Episode_Key",
    "Scenario",
    "Flexible_Label",
    "Dispatchable_Flexible_Label",
    "Flex_Margin_h",
    "V2G_Available_Energy_kWh",
    "Human_Interference_Flag",
]

REQUIRED_RAW_COLUMNS = [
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

KG_NODE_TYPES = [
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
]

KG_EDGE_TYPES = [
    ("Episode", "uses_charger", "Charger"),
    ("Episode", "located_in", "Zone"),
    ("Charger", "located_in", "Zone"),
    ("Episode", "occurs_on", "Day"),
    ("Episode", "occurs_at", "TimeSlot"),
    ("Episode", "has_tariff_period", "TariffPeriod"),
    ("Episode", "has_charger_type", "ChargerType"),
    ("Episode", "has_initial_soc_level", "SOCLevel"),
    ("Episode", "has_weather", "Weather"),
    ("Episode", "has_day_type", "DayType"),
    ("Episode", "has_flexibility_class", "FlexibilityClass"),
]
