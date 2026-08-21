#!/usr/bin/env python3
"""Lever #2: add Elexon DGWS official SOLAR day-ahead forecast (lead-matched) on
top of the +Elexon(wind+demand) production model. Compare +Elexon vs +Elexon+solar
on Dec & Jun (solar matters most in summer midday). Leakage-safe (publishTime<=T0)."""
import importlib.util, sys, glob
from pathlib import Path
import numpy as np, pandas as pd
ROOT = Path("/Users/agiuser/Documents/Code/AI4S"); sys.path.insert(0, str(ROOT))
sp = importlib.util.spec_from_file_location("v2", ROOT/"forecast/v23/_improve_v2.py")
v2 = importlib.util.module_from_spec(sp); sp.loader.exec_module(v2); M = v2.M; I = v2.I
D = ROOT/"data"/"uk_aligned"

def mae(a,b):
    m=np.isfinite(a)&np.isfinite(b); return float(np.mean(np.abs(a[m]-b[m]))) if m.any() else np.nan

def main():
    dg = pd.concat([pd.read_csv(f) for f in glob.glob(str(D/"elexon_DGWS_*.csv"))], ignore_index=True)
    dg = dg[dg["psrType"]=="Solar"].drop_duplicates(["publishTime","startTime"])
    print(f"[dgws] solar rows: {len(dg)}  span {pd.to_datetime(dg['startTime']).min()}..{pd.to_datetime(dg['startTime']).max()}")
    sol_iss = v2.issues_df(dg, "startTime", "quantity", False)

    df=M.load_grid(); ts=df["timestamp"]; ci=df["ci_actual"].to_numpy(float); ci_s=pd.Series(ci)
    neso=df["intensity_forecast"].to_numpy(float)
    ge=(ts.astype("int64")//10**9).to_numpy(); hk=(ts.dt.floor("h").astype("int64")//10**9).to_numpy()
    wf,nd=v2.load_elexon(); wi=v2.issues_df(wf,"startTime","generation",True); ni=v2.issues_df(nd,"startTime","demand",False)

    for tsd,ted in [("2024-12-01","2024-12-31 23:30"),("2024-06-01","2024-06-30 23:30")]:
        TS=pd.Timestamp(tsd,tz="UTC"); TE=pd.Timestamp(ted,tz="UTC"); train=(ts<TS).to_numpy()
        rt=float(np.nanmedian(df["grid_total_mw"].to_numpy(float)[train])/np.nanmedian(nd["demand"]))
        rw=float(np.nanmedian(df["grid_wind_mw"].to_numpy(float)[train])/np.nanmedian(wf["generation"]))
        rs=float(np.nanmedian(df["grid_solar_mw"].to_numpy(float)[train])/max(1.0,np.nanmedian(dg["quantity"])))
        clim,gmean=M.build_climatology(df,train)
        Xall,coln,bi,aug,oi,fi=I.build_cache(df,clim,gmean); nb=len(coln)
        for h in M.HORIZONS:
            w=v2.leadmatched(hk,ge,wi,h,rw); dm=v2.leadmatched(ge,ge,ni,h,rt); so=v2.leadmatched(ge,ge,sol_iss,h,rs)
            Xall[h]=np.hstack([Xall[h], w.reshape(-1,1).astype(np.float32),
                               dm.reshape(-1,1).astype(np.float32), so.reshape(-1,1).astype(np.float32)])
        elex=np.concatenate([aug,[nb,nb+1]]); elex_sol=np.concatenate([aug,[nb,nb+1,nb+2]])
        delta={h:(ci_s.shift(-h).to_numpy()-ci).astype(np.float32) for h in M.HORIZONS}
        tok={h:(ts.shift(-h)<TS).to_numpy() for h in M.HORIZONS}
        origins=np.where((ts>=TS)&(ts<=TE)&np.isfinite(ci))[0][::4]; origins=origins[origins+M.MAX_H<len(df)]
        hol,low=I._is_holiday(ts); stable=1.0-np.clip(hol+low,0,1)[origins]
        def evl(cols):
            sh=[h for h in M.HORIZONS if h<=I.SHORT_MAX]
            ms=I.fit(Xall,delta,ci,sh,train,tok,cols,True); mf=I.fit(Xall,delta,ci,M.HORIZONS,train,tok,cols,False)
            r={}
            for h in M.HORIZONS:
                mdl=ms if h<=I.SHORT_MAX else mf
                d=I.predict(mdl,Xall,h,origins,cols); d_all=I.predict(mdl,Xall,h,np.arange(len(ci)),cols)
                b=I.recent_bias(ci+d_all,ci,origins,h,144); r[h]=mae(ci[origins]+d-0.6*b*stable, ci[origins+h])
            return r
        a=evl(elex); b=evl(elex_sol)
        band=lambda r,lo,hi:np.mean([r[h] for h in M.HORIZONS if lo<=h<=hi])
        print(f"\n{tsd[:7]} (rs={rs:.3f}):  config            <=6h   2-24h   midday(12-16,6h)")
        # midday 6h horizon proxy: just report bands
        print(f"   +Elexon            {band(a,1,12):6.2f} {band(a,4,48):6.2f}")
        print(f"   +Elexon+solar      {band(b,1,12):6.2f} {band(b,4,48):6.2f}  (Δ2-24h={band(b,4,48)-band(a,4,48):+.2f})")
main()
