#!/usr/bin/env python3
"""Robust, resumable, gentle Elexon BMRS fetcher.

Lessons learned: data.elexon.co.uk rate-limits aggressively (parallel streams ->
instant SSL EOF). So: SINGLE stream, gentle pacing, per-chunk append (no progress
lost), a .done sidecar for resume, and a cooldown that rides out rate-limit
windows by RE-TRYING the same chunk (never skipping -> no data gaps).

Usage:
  _fetch_elexon.py --datasets NDF --start 2022-01-01 --end 2025-01-02 --suffix 2022-2024
Re-run the same command after an interruption to resume where it left off.
"""
import argparse
import http.client
import json
import sys
import time
import urllib.request
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
OUTDIR = ROOT / "data" / "uk_aligned"
BASE = "https://data.elexon.co.uk/bmrs/api/v1/datasets"
CHUNK_DAYS = {"WINDFOR": 7, "NDF": 1, "TSDF": 1}


def get(url):
    """Return parsed JSON, or None on failure after a few quick retries."""
    for attempt in range(5):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "ai4s-fetch"})
            with urllib.request.urlopen(req, timeout=90) as r:
                return json.loads(r.read().decode())
        except (urllib.error.URLError, TimeoutError, OSError, ValueError,
                http.client.HTTPException):
            time.sleep(1.0 * (attempt + 1))
    return None


def fetch_dataset(name, start, end, suffix):
    out = OUTDIR / f"elexon_{name}_{suffix}.csv"
    done_path = OUTDIR / f".elexon_{name}_{suffix}.done"
    done = set(done_path.read_text().split()) if done_path.exists() else set()

    chunk = timedelta(days=CHUNK_DAYS.get(name, 1))
    chunks, cur = [], start
    while cur < end:
        nxt = min(cur + chunk, end)
        chunks.append((cur, nxt))
        cur = nxt
    pending = [(a, b) for a, b in chunks
               if a.strftime("%Y-%m-%dT%H:%MZ") not in done]
    print(f"[{name} {suffix}] {len(chunks)} chunks, {len(pending)} pending "
          f"({len(done)} already done)", flush=True)

    consec, total_new = 0, 0
    with open(done_path, "a") as dfh:
        for (cs, ce) in pending:
            key = f"{cs:%Y-%m-%dT%H:%MZ}"
            url = (f"{BASE}/{name}?publishDateTimeFrom={key}"
                   f"&publishDateTimeTo={ce:%Y-%m-%dT%H:%MZ}&format=json")
            js = None
            for big in range(8):                 # ride out rate-limit windows
                js = get(url)
                if js is not None:
                    break
                consec += 1
                cd = min(150, 20 * (big + 1))
                print(f"   {key}: fail -> cooldown {cd}s (consec={consec})", flush=True)
                time.sleep(cd)
            if js is None:
                print(f"   {key}: GAVE UP (left for a later resume run)", flush=True)
                continue
            consec = 0
            data = js.get("data", [])
            if data:
                hdr = not (out.exists() and out.stat().st_size > 50)
                pd.DataFrame(data).to_csv(out, mode="a", header=hdr, index=False)
                total_new += len(data)
            dfh.write(key + "\n"); dfh.flush()
            if cs.day == 1:
                print(f"   {name} {cs:%Y-%m-%d}: +{len(data)} (new rows {total_new})", flush=True)
            time.sleep(1.2)                       # gentle pacing
    n = sum(1 for _ in open(out)) - 1 if out.exists() else 0
    print(f"[done] {name} {suffix}: +{total_new} new ({n} total rows) -> {out}", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2022-01-01")
    ap.add_argument("--end", default="2025-01-02")
    ap.add_argument("--suffix", default="2022-2024")
    ap.add_argument("--datasets", default="NDF")
    a = ap.parse_args()
    start = datetime.fromisoformat(a.start).replace(tzinfo=timezone.utc)
    end = datetime.fromisoformat(a.end).replace(tzinfo=timezone.utc)
    for name in [d.strip() for d in a.datasets.split(",") if d.strip()]:
        print(f"=== fetching {name} {a.suffix} ({a.start}..{a.end}) ===", flush=True)
        fetch_dataset(name, start, end, a.suffix)


if __name__ == "__main__":
    main()
