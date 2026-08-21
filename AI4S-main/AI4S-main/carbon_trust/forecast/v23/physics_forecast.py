#!/usr/bin/env python3
"""Physics-decomposition carbon-intensity forecaster.

Thesis: carbon intensity is a (near-deterministic) function of the generation
mix. We therefore forecast the MIX and map it to CI through fuel-specific
emission factors, rather than regressing CI directly.

At origin T0, for target T0+h (leakage-safe; only <=T0 data + lead-matched
forecasts):
  demand  D̂      <- Elexon NDF lead-matched forecast (publishTime<=T0)
  wind    ŵ      <- Elexon WINDFOR lead-matched forecast
  solar   ŝ      <- irradiance-driven model on fcst_ALLSKY(T0+h) + calendar
  slow s  (nuclear, hydro, biomass, imports) <- persistence of the T0 actual
  fossil  F̂ = max(D̂ - ŵ - ŝ - Σslow, 0), split into gas/coal by the T0 ratio
  CI_hat = Σ_i gen_i·EF_i / D̂      (EF_i fit by NNLS on the training window)

Compared against persistence, NESO@target and the direct-ML model on the same
origins, focusing on the 2-24h band where renewables drive the deviation.
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import nnls
from sklearn.ensemble import HistGradientBoostingRegressor

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

UNI = ROOT / "data" / "uk_aligned" / "uk_unified_edinburgh_2022-01-01_2024-12-31.csv"
WINDFOR_GLOB = "elexon_WINDFOR_*.csv"
NDF_GLOB = "elexon_NDF_*.csv"

SRC = ["grid_gas_mw", "grid_coal_mw", "grid_nuclear_mw", "grid_wind_mw",
       "grid_solar_mw", "grid_hydro_mw", "grid_imports_mw", "grid_biomass_mw"]
SLOW = ["grid_nuclear_mw", "grid_hydro_mw", "grid_imports_mw", "grid_biomass_mw"]

TEST_START = pd.Timestamp("2024-12-01", tz="UTC")
TEST_END = pd.Timestamp("2024-12-31 23:30", tz="UTC")
MAX_H = 48


# ───────────────────────── data / grid ─────────────────────────
def load_grid():
    df = pd.read_csv(UNI)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df = df.sort_values("timestamp").drop_duplicates("timestamp")
    full = pd.date_range(df["timestamp"].min(), df["timestamp"].max(), freq="30min", tz="UTC")
    df = df.set_index("timestamp").reindex(full)
    df.index.name = "timestamp"
    return df.reset_index()


def load_elexon():
    import glob
    d = ROOT / "data" / "uk_aligned"
    wf = pd.concat([pd.read_csv(f) for f in sorted(glob.glob(str(d / WINDFOR_GLOB)))], ignore_index=True)
    nd = pd.concat([pd.read_csv(f) for f in sorted(glob.glob(str(d / NDF_GLOB)))], ignore_index=True)
    wf = wf.drop_duplicates(["publishTime", "startTime"])
    nd = nd.drop_duplicates(["publishTime", "startTime"])
    if "boundary" in nd.columns:
        nd = nd[nd["boundary"] == "N"]
    return wf, nd


def issue_map(df, target_col, value_col, hourly):
    t = pd.to_datetime(df[target_col], utc=True)
    if hourly:
        t = t.dt.floor("h")
    tgt = (t.astype("int64") // 10**9).to_numpy()
    pub = (pd.to_datetime(df["publishTime"], utc=True).astype("int64") // 10**9).to_numpy()
    val = df[value_col].to_numpy(float)
    order = np.lexsort((pub, tgt))
    tgt, pub, val = tgt[order], pub[order], val[order]
    out = {}
    for grp in np.split(np.arange(len(tgt)), np.where(np.diff(tgt) != 0)[0] + 1):
        if grp.size:
            out[int(tgt[grp[0]])] = (pub[grp], val[grp])
    return out


def leadmatched(target_key_epoch, grid_epoch, issues, h, rows):
    """value(target=ts[i+h], latest publishTime<=ts[i]) for origin rows i."""
    tk = pd.Series(target_key_epoch).shift(-h).to_numpy()
    out = np.full(len(grid_epoch), np.nan)
    for i in rows:
        k = tk[i]
        if not np.isfinite(k):
            continue
        ent = issues.get(int(k))
        if ent is None:
            continue
        pubs, vals = ent
        j = np.searchsorted(pubs, grid_epoch[i], side="right") - 1
        if j >= 0:
            out[i] = vals[j]
    return out


def mae(a, b):
    m = np.isfinite(a) & np.isfinite(b)
    return float(np.mean(np.abs(a[m] - b[m]))) if m.any() else np.nan


def main():
    df = load_grid()
    ts = df["timestamp"]
    ci = df["ci_actual"].to_numpy(float)
    neso = df["intensity_forecast"].to_numpy(float)
    grid_epoch = (ts.astype("int64") // 10**9).to_numpy()
    hour_key = (ts.dt.floor("h").astype("int64") // 10**9).to_numpy()
    train = (ts < TEST_START).to_numpy()

    # 1) fit emission factors (NNLS) on training mix shares
    G = df[SRC].to_numpy(float)
    tot = df["grid_total_mw"].to_numpy(float)
    fin = np.isfinite(G).all(1) & np.isfinite(tot) & (tot > 1000) & np.isfinite(ci)
    share = np.divide(G, tot[:, None], out=np.full_like(G, np.nan), where=(tot[:, None] > 0))
    trm = train & fin & np.isfinite(share).all(1)
    EF, _ = nnls(share[trm], ci[trm])
    EF = {s: EF[k] for k, s in enumerate(SRC)}
    print("[EF] fitted (gCO2/kWh):", {s.replace("grid_", "").replace("_mw", ""): round(v, 1) for s, v in EF.items()})

    # 2) solar model: grid_solar_mw ~ irradiance forecast + calendar (train)
    irr = df.get("fcst_ALLSKY_SFC_SW_DWN", pd.Series(np.nan, index=df.index)).to_numpy(float)
    hh = ts.dt.hour.to_numpy(float)
    mo = ts.dt.month.to_numpy(float)
    Xs = np.column_stack([irr, irr**2, np.sin(2*np.pi*hh/24), np.cos(2*np.pi*hh/24),
                          np.sin(2*np.pi*mo/12), np.cos(2*np.pi*mo/12)])
    sol = df["grid_solar_mw"].to_numpy(float)
    sm = train & np.isfinite(Xs).all(1) & np.isfinite(sol)
    solar_model = HistGradientBoostingRegressor(max_iter=150, max_leaf_nodes=31).fit(Xs[sm], sol[sm])

    # 3) lead-matched exogenous forecasts (Elexon), calibrated to grid_total basis
    wf, nd = load_elexon()
    wf_iss = issue_map(wf, "startTime", "generation", hourly=True)
    nd_iss = issue_map(nd, "startTime", "demand", hourly=False)
    # calibration ratios (train): Elexon scope -> unified grid_*_mw scope
    wfl = wf.copy(); wfl["st"] = pd.to_datetime(wfl["startTime"], utc=True)
    ndl = nd.copy(); ndl["st"] = pd.to_datetime(ndl["startTime"], utc=True)
    r_total = float(np.nanmedian(df["grid_total_mw"].to_numpy(float)[trm]) /
                    np.nanmedian(ndl["demand"].to_numpy(float)))
    r_wind = float(np.nanmedian(df["grid_wind_mw"].to_numpy(float)[trm]) /
                   np.nanmedian(wfl["generation"].to_numpy(float)))
    print(f"[calib] grid_total/NDF={r_total:.3f}  grid_wind/WINDFOR={r_wind:.3f}")

    # 3b) GAS dispatch model: grid_gas_mw ~ (total, wind, solar, nuclear, imports,
    # calendar). Captures the merit-order coupling "more wind -> less gas" WITHOUT
    # the residual-closure bias (the 8 sources do not sum to grid_total: ~6.6%).
    tot_a = df["grid_total_mw"].to_numpy(float)
    wnd_a = df["grid_wind_mw"].to_numpy(float)
    sol_a = df["grid_solar_mw"].to_numpy(float)
    nuc_a = df["grid_nuclear_mw"].to_numpy(float)
    imp_a = df["grid_imports_mw"].to_numpy(float)
    gas_a = df["grid_gas_mw"].to_numpy(float)
    Xg = np.column_stack([tot_a, wnd_a, sol_a, nuc_a, imp_a,
                          np.sin(2*np.pi*hh/24), np.cos(2*np.pi*hh/24),
                          np.sin(2*np.pi*mo/12), np.cos(2*np.pi*mo/12)])
    gm = train & np.isfinite(Xg).all(1) & np.isfinite(gas_a)
    gas_model = HistGradientBoostingRegressor(max_iter=300, max_leaf_nodes=63,
                                              min_samples_leaf=40).fit(Xg[gm], gas_a[gm])

    origins = np.where((ts >= TEST_START) & (ts <= TEST_END) & np.isfinite(ci))[0][::4]
    origins = origins[origins + MAX_H < len(df)]
    print(f"[eval] {len(origins)} Dec origins")

    HS = list(range(1, MAX_H + 1))
    nuc = df["grid_nuclear_mw"].to_numpy(float)
    hyd = df["grid_hydro_mw"].to_numpy(float)
    imp = pd.Series(df["grid_imports_mw"].to_numpy(float))
    bio = pd.Series(df["grid_biomass_mw"].to_numpy(float))
    coal = pd.Series(df["grid_coal_mw"].to_numpy(float))
    EFv = np.array([EF["grid_gas_mw"], EF["grid_coal_mw"], EF["grid_nuclear_mw"],
                    EF["grid_wind_mw"], EF["grid_solar_mw"], EF["grid_hydro_mw"],
                    EF["grid_imports_mw"], EF["grid_biomass_mw"]])

    ci_phys = {h: np.full(len(origins), np.nan) for h in HS}
    for h in HS:
        wind_f = leadmatched(hour_key, grid_epoch, wf_iss, h, origins)[origins] * r_wind
        dem_f = leadmatched(grid_epoch, grid_epoch, nd_iss, h, origins)[origins] * r_total
        irr_t = pd.Series(irr).shift(-h).to_numpy()[origins]
        hh_t = pd.Series(hh).shift(-h).to_numpy()[origins]
        mo_t = pd.Series(mo).shift(-h).to_numpy()[origins]
        Xs_t = np.column_stack([irr_t, irr_t**2, np.sin(2*np.pi*hh_t/24), np.cos(2*np.pi*hh_t/24),
                                np.sin(2*np.pi*mo_t/12), np.cos(2*np.pi*mo_t/12)])
        solar_f = np.where(np.isfinite(Xs_t).all(1),
                           np.clip(solar_model.predict(np.nan_to_num(Xs_t)), 0, None), 0.0)
        nuc_f = np.nan_to_num(nuc[origins])                          # persistence (smooth)
        hyd_f = np.nan_to_num(hyd[origins])
        imp_f = np.nan_to_num(imp.shift(48 - h).to_numpy()[origins]) # same-hour-yesterday
        bio_f = np.nan_to_num(bio.shift(48 - h).to_numpy()[origins])
        coal_f = np.nan_to_num(coal.shift(48 - h).to_numpy()[origins])
        # gas via dispatch model on FORECASTED drivers (merit-order coupling)
        Xg_t = np.column_stack([dem_f, np.nan_to_num(wind_f), solar_f, nuc_f, imp_f,
                                np.sin(2*np.pi*hh_t/24), np.cos(2*np.pi*hh_t/24),
                                np.sin(2*np.pi*mo_t/12), np.cos(2*np.pi*mo_t/12)])
        gas_f = np.clip(gas_model.predict(np.nan_to_num(Xg_t)), 0, None)
        gens = np.column_stack([gas_f, coal_f, nuc_f, np.nan_to_num(wind_f), solar_f,
                                hyd_f, imp_f, bio_f])
        total_hat = gens.sum(1)
        with np.errstate(invalid="ignore", divide="ignore"):
            ci_phys[h] = np.where(total_hat > 0, (gens * EFv).sum(1) / total_hat, np.nan)

    # report 2-24h
    print("\n" + "=" * 64)
    print(f"PHYSICS-DECOMPOSITION FORECAST  |  2024-12  |  {len(origins)} origins")
    print("=" * 64)
    print(f"{'horizon':>8} | {'PHYSICS':>8} | {'persist':>8} | {'NESO':>8}")
    print("-" * 64)
    band_p, band_pe, band_n, cnt = 0, 0, 0, 0
    for h in HS:
        tgt = origins + h
        truth = ci[tgt]
        mp = mae(ci_phys[h], truth)
        me = mae(ci[origins], truth)
        mn = mae(neso[tgt], truth)
        if h in [4, 8, 12, 24, 36, 48]:
            print(f"{h/2:>7g}h | {mp:8.2f} | {me:8.2f} | {mn:8.2f}")
        if 4 <= h <= 48:   # 2-24h band
            band_p += mp; band_pe += me; band_n += mn; cnt += 1
    print("-" * 64)
    print(f"2-24h mean:  PHYSICS={band_p/cnt:.2f}  persist={band_pe/cnt:.2f}  NESO={band_n/cnt:.2f}")


if __name__ == "__main__":
    main()
