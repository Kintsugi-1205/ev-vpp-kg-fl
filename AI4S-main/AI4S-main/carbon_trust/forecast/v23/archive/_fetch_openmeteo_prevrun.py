#!/usr/bin/env python3
"""Fetch Open-Meteo Previous-Runs (lead-matched) weather forecasts for GB regions.

previous_day1 = the value that was forecast ~24h before the valid time, i.e. a
genuine 24h-ahead forecast (leakage-safe for any origin T0 <= target-24h). Used
to (a) quantify how optimistic the dataset's stitched short-lead weather is, and
(b) build a strictly lead-matched <=24h variant.

Output: data/uk_aligned/openmeteo_prevrun_2022-01-01_2024-12-31.csv
"""
import json
import sys
import time
import urllib.request
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data" / "uk_aligned" / "openmeteo_prevrun_2022-01-01_2024-12-31.csv"

START, END = "2022-01-01", "2024-12-31"
REGIONS = {
    "edinburgh": (55.95, -3.18),
    "humber":    (53.70, -0.30),
    "highlands": (57.50, -4.50),
    "wales":     (52.50, -4.00),
}
# edinburgh gets the full set; others just wind (matches dataset's regional cols)
FULL_VARS = ["wind_speed_100m_previous_day1", "temperature_2m_previous_day1",
             "shortwave_radiation_previous_day1", "cloud_cover_previous_day1"]
WIND_ONLY = ["wind_speed_100m_previous_day1"]


def fetch(lat, lon, vars_):
    url = ("https://previous-runs-api.open-meteo.com/v1/forecast"
           f"?latitude={lat}&longitude={lon}&start_date={START}&end_date={END}"
           f"&hourly={','.join(vars_)}&timezone=UTC&wind_speed_unit=kmh")
    last = None
    for attempt in range(6):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "ai4s-fetch"})
            with urllib.request.urlopen(req, timeout=90) as r:
                return json.loads(r.read().decode())
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
            last = e
            print(f"   retry {attempt+1}/6 after error: {e}", file=sys.stderr)
            time.sleep(2 ** attempt)
    raise RuntimeError(f"failed after retries: {last}")


def main():
    import pandas as pd
    frames = {}
    for region, (lat, lon) in REGIONS.items():
        vars_ = FULL_VARS if region == "edinburgh" else WIND_ONLY
        print(f"[fetch] {region} ({lat},{lon}) vars={len(vars_)} ...")
        js = fetch(lat, lon, vars_)
        h = js["hourly"]
        df = pd.DataFrame(h)
        df = df.rename(columns={"time": "timestamp"})
        # prefix region
        ren = {}
        for v in vars_:
            short = v.replace("_previous_day1", "")
            ren[v] = f"pr1_{short}_{region}" if region != "edinburgh" else f"pr1_{short}"
        df = df.rename(columns=ren)
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
        frames[region] = df.set_index("timestamp")
        print(f"   got {len(df)} hourly rows, cols={list(ren.values())}")
        time.sleep(1)

    out = pd.concat(frames.values(), axis=1).reset_index()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(OUT, index=False)
    print(f"[done] {len(out)} rows x {len(out.columns)} cols -> {OUT}")
    print(out.head(3).to_string())
    print("coverage:", out['timestamp'].min(), "->", out['timestamp'].max(),
          " nulls in pr1_wind_speed_100m:", out['pr1_wind_speed_100m'].isna().sum())


if __name__ == "__main__":
    main()
