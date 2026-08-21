#!/usr/bin/env python3
"""Levers #4 (LightGBM+XGBoost ensemble) + #6 (tuning) on top of the +Elexon
feature set. Dec-2024, full 3-yr train, leakage-safe."""
import importlib.util, sys, glob
from pathlib import Path
import numpy as np, pandas as pd
import lightgbm as lgb, xgboost as xgb
ROOT = Path("/Users/agiuser/Documents/Code/AI4S"); sys.path.insert(0, str(ROOT))
sp = importlib.util.spec_from_file_location("v2", ROOT/"forecast/v23/_improve_v2.py")
v2 = importlib.util.module_from_spec(sp); sp.loader.exec_module(v2); M = v2.M; I = v2.I
TS, TE = pd.Timestamp("2024-12-01", tz="UTC"), pd.Timestamp("2024-12-31 23:30", tz="UTC")

def mae(a,b):
    m=np.isfinite(a)&np.isfinite(b); return float(np.mean(np.abs(a[m]-b[m]))) if m.any() else np.nan

def main():
    df=M.load_grid(); ts=df["timestamp"]; ci=df["ci_actual"].to_numpy(float); ci_s=pd.Series(ci)
    neso=df["intensity_forecast"].to_numpy(float)
    ge=(ts.astype("int64")//10**9).to_numpy(); hk=(ts.dt.floor("h").astype("int64")//10**9).to_numpy()
    wf,nd=v2.load_elexon(); wi=v2.issues_df(wf,"startTime","generation",True); ni=v2.issues_df(nd,"startTime","demand",False)
    tr0=(ts<TS).to_numpy()
    rt=float(np.nanmedian(df["grid_total_mw"].to_numpy(float)[tr0])/np.nanmedian(nd["demand"]))
    rw=float(np.nanmedian(df["grid_wind_mw"].to_numpy(float)[tr0])/np.nanmedian(wf["generation"]))
    train=tr0
    clim,gmean=M.build_climatology(df,train)
    Xall,coln,bi,aug,oi,fi=I.build_cache(df,clim,gmean); nb=len(coln)
    for h in M.HORIZONS:
        w=v2.leadmatched(hk,ge,wi,h,rw); dm=v2.leadmatched(ge,ge,ni,h,rt)
        Xall[h]=np.hstack([Xall[h], w.reshape(-1,1).astype(np.float32), dm.reshape(-1,1).astype(np.float32)])
    cols=np.concatenate([aug,[nb,nb+1]])
    delta={h:(ci_s.shift(-h).to_numpy()-ci).astype(np.float32) for h in M.HORIZONS}
    tok={h:(ts.shift(-h)<TS).to_numpy() for h in M.HORIZONS}
    origins=np.where((ts>=TS)&(ts<=TE)&np.isfinite(ci))[0][::4]; origins=origins[origins+M.MAX_H<len(df)]
    hol,low=I._is_holiday(ts); stable=1.0-np.clip(hol+low,0,1)[origins]
    SHORT=[h for h in M.HORIZONS if h<=I.SHORT_MAX]

    P_LGB={"objective":"regression_l1","metric":"mae","learning_rate":0.04,"num_leaves":95,
           "max_depth":9,"min_child_samples":40,"subsample":0.8,"subsample_freq":1,
           "colsample_bytree":0.8,"verbose":-1}  # #6 tuned (was lr.05/leaves63)
    def fit_lgb(hs):
        Xs,ys,ws=[],[],[]
        for h in hs:
            sel=train&tok[h]&np.isfinite(delta[h])&np.isfinite(ci)
            Xs.append(Xall[h][sel][:,cols]); ys.append(delta[h][sel]); ws.append(np.full(int(sel.sum()),M.horizon_weight(h),np.float32))
        return lgb.train(P_LGB,lgb.Dataset(np.vstack(Xs),np.concatenate(ys),weight=np.concatenate(ws)),num_boost_round=600)
    def fit_xgb(hs):
        Xs,ys,ws=[],[],[]
        for h in hs:
            sel=train&tok[h]&np.isfinite(delta[h])&np.isfinite(ci)
            Xs.append(Xall[h][sel][:,cols]); ys.append(delta[h][sel]); ws.append(np.full(int(sel.sum()),M.horizon_weight(h),np.float32))
        m=xgb.XGBRegressor(n_estimators=500,learning_rate=0.04,max_depth=8,subsample=0.8,
                           colsample_bytree=0.8,reg_lambda=3.0,n_jobs=0,objective="reg:absoluteerror")
        m.fit(np.vstack(Xs),np.concatenate(ys),sample_weight=np.concatenate(ws)); return m
    print("[train] LGB(tuned) + XGB per-horizon...")
    ls={h:fit_lgb([h]) for h in SHORT}; lf=fit_lgb(M.HORIZONS)
    xs={h:fit_xgb([h]) for h in SHORT}; xf=fit_xgb(M.HORIZONS)

    def bias(predfn,h):  # robust per-horizon, leakage-safe
        d_all=predfn(np.arange(len(ci)))
        return I.recent_bias(ci+d_all,ci,origins,h,144)
    res={"LGB":{}, "XGB":{}, "ENSEMBLE":{}}
    for h in M.HORIZONS:
        Xo=Xall[h][origins][:,cols]; Xall_h=Xall[h][:,cols]
        ml=(ls[h] if h<=I.SHORT_MAX else lf); mx=(xs[h] if h<=I.SHORT_MAX else xf)
        dl=np.clip(ml.predict(Xo),-400,400); dx=np.clip(mx.predict(Xo),-400,400)
        bl=I.recent_bias(ci+np.clip(ml.predict(Xall_h),-400,400),ci,origins,h,144)
        bx=I.recent_bias(ci+np.clip(mx.predict(Xall_h),-400,400),ci,origins,h,144)
        cl=ci[origins]+dl-0.6*bl*stable; cx=ci[origins]+dx-0.6*bx*stable
        ce=0.5*cl+0.5*cx
        tr=ci[origins+h]
        res["LGB"][h]=mae(cl,tr); res["XGB"][h]=mae(cx,tr); res["ENSEMBLE"][h]=mae(ce,tr)
    nres={h:mae(neso[origins+h],ci[origins+h]) for h in M.HORIZONS}
    band=lambda r,lo,hi:np.mean([r[h] for h in M.HORIZONS if lo<=h<=hi])
    print("\nDec-2024 (+Elexon features, full 3yr):")
    print(f"  {'cfg':<10} | {'2h':>6} {'6h':>6} {'12h':>6} {'24h':>6} | {'<=6h':>6} {'2-24h':>6}")
    for k in ["LGB","XGB","ENSEMBLE"]:
        r=res[k]; print(f"  {k:<10} | {r[4]:6.2f} {r[12]:6.2f} {r[24]:6.2f} {r[48]:6.2f} | {band(r,1,12):6.2f} {band(r,4,48):6.2f}")
    print(f"  {'NESO':<10} | {nres[4]:6.2f} {nres[12]:6.2f} {nres[24]:6.2f} {nres[48]:6.2f} | {band(nres,1,12):6.2f} {band(nres,4,48):6.2f}")
main()
