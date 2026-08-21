#!/usr/bin/env python3
"""碳交易-绿证数据集构建脚本（任务书标准数据集 ③）.

整合多源数据，产出"碳交易-绿证数据集"交付物，核心标注为
**充电行为对应绿电占比**（任务书原文口径），同时附带峰谷时段
关联标签（与数据集①口径互通）：

数据源
------
1. 真实充电会话:  data/gridcharge/samples/december-2022.csv （UK GridCharge, 169k 会话）
2. 电网碳强度:    data/gridcharge/historical_carbon/uk_carbon_2022_2025.csv （30min 分辨率）
3. 发电结构:      data/uk_aligned/neso_genmix_2022-01-01_2024-12-31.csv （NESO, 30min）
   绿电占比 = (wind + solar + hydro) / 100
4. 仿真充电会话:  data/EV_Dataset_{Office,Residential,Commercial,Highway}.csv （1s 分辨率）
   绿电占比标注采用上海/华东口径：carbon_trust.engine.cef_curve.compute_load_profile_hourly
   负荷曲线 + 6 月电力结构（Total 80.9 / Wind 2.9 / Solar 0.9 GWh，与 lca_6 一致）
5. 上海站点画像:  数据集构建/150个附近充电站简要信息/上海地区充电站简易信息.xlsx （可选）
6. 深圳真实数据:  数据集构建/data/深圳充电/ST-EVCDP （站点 5min 占用/充电量/电价，可选）

输出（data/output/carbon_green_cert_dataset/）
--------------------------------------------
- charging_sessions_green_labeled.csv   真实会话逐条绿电占比/碳排标注
- simulated_sessions_green_labeled.csv  仿真会话（episode 级）绿电占比标注
- green_cert_records.csv                绿证交易记录（1 绿证 = 1 MWh 绿电，确定性 ID）
- operator_carbon_report.csv            运营主体（充电点）碳排放报告
- station_profiles_shanghai.csv         上海 150 站点画像（桩型/功率/分时电价）
- shenzhen_station_hourly.csv           深圳站点小时级充电量/电价/占用
- dataset_manifest.json                 SHA-256 数据溯源清单（对接 trust 层口径）
- README.md                             字段说明与标注方法学

用法:  python scripts/build_carbon_green_cert_dataset.py
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from carbon_trust.engine.cef_curve import compute_load_profile_hourly  # noqa: E402

# ---------------------------------------------------------------------------
# 路径与常量
# ---------------------------------------------------------------------------

OUT_DIR = PROJECT_ROOT / "data/output/carbon_green_cert_dataset"

SESSIONS_CSV = PROJECT_ROOT / "data/gridcharge/samples/december-2022.csv"
CI_CSV = PROJECT_ROOT / "data/gridcharge/historical_carbon/uk_carbon_2022_2025.csv"
GENMIX_CSV = PROJECT_ROOT / "data/uk_aligned/neso_genmix_2022-01-01_2024-12-31.csv"

SIM_SCENARIOS = ["Office", "Residential", "Commercial", "Highway"]
SIM_CSV_TPL = str(PROJECT_ROOT / "data/EV_Dataset_{}.csv")

# 外部素材（数据集构建文件夹）——缺失时自动跳过对应表
EXTERNAL_BASE = Path(
    "/Users/cyyc0310/Documents/我为我导扛大旗/项目/AI for Science/数据集构建"
)
SHANGHAI_XLSX = EXTERNAL_BASE / "150个附近充电站简要信息/上海地区充电站简易信息.xlsx"
STEVCDP_DIR = EXTERNAL_BASE / "data/深圳充电/ST-EVCDP"

GREEN_FUELS = ["fuel_wind", "fuel_solar", "fuel_hydro"]
SLOT_SECONDS = 1800  # 30 分钟槽位

# 绿证判定阈值：会话时段绿电占比 >= 50% 视为可核发绿证的绿色充电行为
GREEN_CERT_THRESHOLD = 0.50

# 上海 6 月电力结构（GWh，与 lca_6.py nbs_stats 一致）
SH_POWER_JUNE = {"total": 80.9, "wind": 2.9, "solar": 0.9}
# 华东残差电源生命周期加权 CEF（docs/archive/AGENTS.md：~689.4 g/kWh 含上游）
CEF_NONGREEN_G_KWH = 689.4
# 绿电生命周期 CEF（风 12.1 / 光 44.0 按 6 月出力比 2.9:0.9 加权 ≈ 19.7）
CEF_GREEN_G_KWH = (12.1 * 2.9 + 44.0 * 0.9) / (2.9 + 0.9)

# 上海分时电价峰谷标签（谷 22-6，峰 8-11 与 18-21，其余平段）
def sh_period_label(hour: int) -> str:
    if hour >= 22 or hour < 6:
        return "valley"
    if 8 <= hour < 11 or 18 <= hour < 21:
        return "peak"
    return "flat"


# ---------------------------------------------------------------------------
# 30min 槽位查找表（prefix-sum，支持跨槽位会话的均值标注）
# ---------------------------------------------------------------------------

def _build_slot_lut(csv_path: Path, value_from: str) -> tuple[np.ndarray, int]:
    """将 30min 时序 CSV 转为按绝对槽位号索引的稠密数组（缺口线性插值）。

    Returns (values, slot0)：values[i] 对应绝对槽位 slot0 + i。
    """
    df = pd.read_csv(csv_path)
    ts = pd.to_datetime(df["timestamp"], utc=True)
    slots = (ts.astype("int64") // 10**9 // SLOT_SECONDS).to_numpy()
    if value_from == "ci":
        vals = df["intensity_actual"].astype(float).to_numpy()
    else:  # green ratio
        vals = df[GREEN_FUELS].sum(axis=1).astype(float).to_numpy() / 100.0

    slot0, slot1 = int(slots.min()), int(slots.max())
    dense = np.full(slot1 - slot0 + 1, np.nan)
    dense[slots - slot0] = vals
    # 缺口插值 + 端点填充
    s = pd.Series(dense).interpolate(limit_direction="both")
    return s.to_numpy(), slot0


def _range_mean(values: np.ndarray, slot0: int,
                start_slots: np.ndarray, end_slots: np.ndarray) -> np.ndarray:
    """向量化计算 [start, end]（含端点）槽位区间均值。"""
    prefix = np.concatenate([[0.0], np.cumsum(values)])
    lo = np.clip(start_slots - slot0, 0, len(values) - 1)
    hi = np.clip(end_slots - slot0, 0, len(values) - 1)
    return (prefix[hi + 1] - prefix[lo]) / (hi - lo + 1)


# ---------------------------------------------------------------------------
# 表 1：真实充电会话绿电标注
# ---------------------------------------------------------------------------

def build_real_sessions() -> pd.DataFrame:
    print("[1/6] 真实充电会话绿电标注 ...")
    df = pd.read_csv(SESSIONS_CSV)
    df = df.rename(columns={
        "Start": "session_start", "Duration": "duration",
        "Consumed(kWh)": "energy_kwh", "Paid(gbp)": "paid_gbp",
        "CP ID": "cp_id", "Connector": "connector",
    })
    start = pd.to_datetime(df["session_start"], utc=True)
    dur = pd.to_timedelta(df["duration"], errors="coerce")
    df = df[dur.notna() & (df["energy_kwh"] > 0)].copy()
    start, dur = start[df.index], dur[df.index]

    dur_h = dur.dt.total_seconds() / 3600.0
    epoch = start.astype("int64") // 10**9
    start_slot = (epoch // SLOT_SECONDS).to_numpy()
    end_slot = ((epoch + dur.dt.total_seconds().astype("int64")) // SLOT_SECONDS).to_numpy()

    ci_lut, ci_slot0 = _build_slot_lut(CI_CSV, "ci")
    gr_lut, gr_slot0 = _build_slot_lut(GENMIX_CSV, "green")

    ci = _range_mean(ci_lut, ci_slot0, start_slot, end_slot)
    green = np.clip(_range_mean(gr_lut, gr_slot0, start_slot, end_slot), 0.0, 1.0)

    out = pd.DataFrame({
        "session_id": [f"GC-{i:07d}" for i in range(len(df))],
        "source": "gridcharge_uk_dec2022",
        "cp_id": df["cp_id"].astype(str).values,
        "connector": df["connector"].values,
        "session_start": start.dt.strftime("%Y-%m-%d %H:%M:%S").values,
        "duration_h": dur_h.round(4).values,
        "energy_kwh": df["energy_kwh"].astype(float).values,
        "paid_gbp": df["paid_gbp"].astype(float).values,
        "arrival_hour": start.dt.hour.values,
        "period_label": [sh_period_label(h) for h in start.dt.hour],
        "ci_g_per_kwh": np.round(ci, 2),
        "green_ratio": np.round(green, 4),
    })
    out["green_energy_kwh"] = (out["energy_kwh"] * out["green_ratio"]).round(4)
    out["co2_kg"] = (out["energy_kwh"] * out["ci_g_per_kwh"] / 1000.0).round(4)
    out["green_cert_eligible"] = (out["green_ratio"] >= GREEN_CERT_THRESHOLD).astype(int)
    print(f"    {len(out)} 条会话，绿证合格率 {out['green_cert_eligible'].mean():.1%}，"
          f"平均绿电占比 {out['green_ratio'].mean():.1%}")
    return out


# ---------------------------------------------------------------------------
# 表 2：仿真会话绿电标注（上海/华东口径）
# ---------------------------------------------------------------------------

def _shanghai_green_curve() -> np.ndarray:
    """24 小时绿电占比曲线 g(h) = (风电+光伏)/总出力（上海 6 月口径）。

    - 总出力: 华东电网典型日负荷曲线（compute_load_profile_hourly，项目内既有口径）
    - 光伏: 6-18 时正弦钟形，月总电量 0.9 GWh
    - 风电: 全天平稳，月总电量 2.9 GWh
    """
    total_kw = compute_load_profile_hourly(SH_POWER_JUNE["total"], day=15, month=6, year=2025)
    hours = np.arange(24)
    solar_shape = np.clip(np.sin(np.pi * (hours - 6) / 12.0), 0.0, None)
    day_solar_kwh = SH_POWER_JUNE["solar"] * 1e6 / 30
    solar_kw = solar_shape / solar_shape.sum() * day_solar_kwh
    wind_kw = np.full(24, SH_POWER_JUNE["wind"] * 1e6 / (30 * 24))
    return np.clip((solar_kw + wind_kw) / total_kw, 0.0, 1.0)


def build_sim_sessions() -> pd.DataFrame:
    print("[2/6] 仿真充电会话绿电标注（四场景，episode 级） ...")
    g_curve = _shanghai_green_curve()
    frames = []
    for scen in SIM_SCENARIOS:
        df = pd.read_csv(SIM_CSV_TPL.format(scen))
        hour = (df["TimeOfDay_s"] // 3600).astype(int) % 24
        df["_g"] = g_curve[hour.to_numpy()]
        df["_e_kwh"] = df["Power_kW"] / 3600.0  # 1s 采样

        grp = df.groupby("Episode_ID")
        agg = pd.DataFrame({
            "energy_kwh": grp["_e_kwh"].sum(),
            "green_energy_kwh": grp.apply(
                lambda x: (x["_e_kwh"] * x["_g"]).sum(), include_groups=False),
            "duration_h": grp.size() / 3600.0,
            "start_s": grp["TimeOfDay_s"].min(),
            "avg_power_kw": grp["Power_kW"].mean(),
            "charger_type": grp["Charger_Type_Code"].first(),
            "rated_power_kw": grp["Rated_Power_kW"].first(),
            "avg_soc_pct": grp["SOC_percent"].mean(),
            "tariff_cny_kwh": grp["Tariff_CNY_per_kWh"].first(),
        }).reset_index()
        agg["scenario"] = scen
        frames.append(agg)

    out = pd.concat(frames, ignore_index=True)
    out["green_ratio"] = (out["green_energy_kwh"] / out["energy_kwh"]).clip(0, 1)
    out["ci_g_per_kwh"] = (out["green_ratio"] * CEF_GREEN_G_KWH
                           + (1 - out["green_ratio"]) * CEF_NONGREEN_G_KWH)
    out["co2_kg"] = out["energy_kwh"] * out["ci_g_per_kwh"] / 1000.0
    out["arrival_hour"] = (out["start_s"] // 3600).astype(int) % 24
    out["period_label"] = out["arrival_hour"].map(sh_period_label)
    out["green_cert_eligible"] = 0  # 上海 6 月电网侧绿电占比 <50%，会话级均不满足核发阈值
    out["session_id"] = [f"SIM-{s[:3].upper()}-{int(e):04d}"
                         for s, e in zip(out["scenario"], out["Episode_ID"])]
    out["source"] = "simulation_shanghai_4scenario"

    cols = ["session_id", "source", "scenario", "Episode_ID", "arrival_hour",
            "period_label", "duration_h", "energy_kwh", "avg_power_kw",
            "charger_type", "rated_power_kw", "avg_soc_pct", "tariff_cny_kwh",
            "green_ratio", "green_energy_kwh", "ci_g_per_kwh", "co2_kg",
            "green_cert_eligible"]
    out = out[cols].round(4)
    print(f"    {len(out)} 个 episode，平均绿电占比 {out['green_ratio'].mean():.1%}")
    return out


# ---------------------------------------------------------------------------
# 表 3：绿证交易记录（确定性 ID，防双重计算口径与 anti_double_count 一致）
# ---------------------------------------------------------------------------

def build_green_certs(real: pd.DataFrame) -> pd.DataFrame:
    """绿证核发主体为 VPP 聚合商：将全部合格会话的绿电按日聚合后核发整证，
    不足 1 MWh 的余量逐日结转（carry-over），与中国绿证口径一致。"""
    print("[3/6] 绿证交易记录 ...")
    eligible = real[real["green_cert_eligible"] == 1].copy()
    eligible["date"] = eligible["session_start"].str[:10]
    agg = (eligible.groupby("date")
           .agg(green_kwh=("green_energy_kwh", "sum"),
                sessions=("session_id", "count"),
                cp_count=("cp_id", "nunique"),
                mean_green_ratio=("green_ratio", "mean"),
                co2_avoided_kg=("co2_kg", "sum"))
           .reset_index()
           .sort_values("date")
           .reset_index(drop=True))
    # 中国绿证口径：1 张绿证 = 1 MWh 绿电；不足部分逐日结转
    carry = 0.0
    issued, residuals = [], []
    for kwh in agg["green_kwh"]:
        avail = carry + kwh
        n = int(avail // 1000)
        carry = avail - n * 1000
        issued.append(n)
        residuals.append(round(carry, 4))
    agg["certs_issued"] = issued
    agg["carryover_kwh"] = residuals
    agg["aggregator_id"] = "VPP-UK-GRIDCHARGE"
    agg["cert_id"] = [
        "GEC-" + hashlib.sha256(
            f"VPP-UK-GRIDCHARGE|{r.date}|{r.green_kwh:.4f}".encode()).hexdigest()[:16]
        for r in agg.itertuples()
    ]
    agg["status"] = "issued"
    agg["registry"] = "carbon_green_cert_dataset_v1"
    cols = ["cert_id", "aggregator_id", "date", "sessions", "cp_count",
            "green_kwh", "mean_green_ratio", "co2_avoided_kg",
            "certs_issued", "carryover_kwh", "status", "registry"]
    out = agg[cols].round(4)
    print(f"    {len(out)} 条记录，绿电总量 {out['green_kwh'].sum()/1000:.1f} MWh，"
          f"整证 {out['certs_issued'].sum()} 张")
    return out


# ---------------------------------------------------------------------------
# 表 4：运营主体碳排放报告（企业碳排放报告要素）
# ---------------------------------------------------------------------------

def build_operator_report(real: pd.DataFrame) -> pd.DataFrame:
    print("[4/6] 运营主体碳排放报告 ...")
    rep = (real.groupby("cp_id")
           .agg(sessions=("session_id", "count"),
                energy_kwh=("energy_kwh", "sum"),
                co2_kg=("co2_kg", "sum"),
                green_kwh=("green_energy_kwh", "sum"),
                mean_ci_g_per_kwh=("ci_g_per_kwh", "mean"),
                mean_green_ratio=("green_ratio", "mean"))
           .reset_index())
    rep["report_period"] = "2022-12"
    rep["green_share_pct"] = (rep["green_kwh"] / rep["energy_kwh"] * 100).round(2)
    rep["scope2_intensity_g_per_kwh"] = (rep["co2_kg"] * 1000 / rep["energy_kwh"]).round(2)
    out = rep.round(4).sort_values("energy_kwh", ascending=False).reset_index(drop=True)
    print(f"    {len(out)} 个运营点位")
    return out


# ---------------------------------------------------------------------------
# 表 5：上海 150 站点画像（可选）
# ---------------------------------------------------------------------------

def _parse_tariff_segments(text: str) -> str:
    """'0-6 0.98\n6-8 1.40 ...' → JSON [{start,end,price}, ...]"""
    segs = []
    for m in re.finditer(r"(\d{1,2})-(\d{1,2})\s+([\d.]+)", str(text)):
        segs.append({"start_h": int(m.group(1)), "end_h": int(m.group(2)),
                     "price_cny_kwh": float(m.group(3))})
    return json.dumps(segs, ensure_ascii=False)


def build_shanghai_stations() -> pd.DataFrame | None:
    if not SHANGHAI_XLSX.exists():
        print("[5/6] 上海站点画像：源文件缺失，跳过")
        return None
    print("[5/6] 上海 150 站点画像 ...")
    xl = pd.read_excel(SHANGHAI_XLSX)

    def count_of(text: str, kind: str) -> int:
        pat = {"ultra": r"超快充(\d+)", "fast": r"(?<!超)快充(\d+)", "slow": r"慢充(\d+)"}[kind]
        m = re.search(pat, str(text))
        return int(m.group(1)) if m else 0

    powers = xl["功率"].astype(str).apply(
        lambda t: [float(x) for x in re.findall(r"([\d.]+)\s*kw", t, re.I)])
    out = pd.DataFrame({
        "station_id": [f"SH-{i:03d}" for i in range(1, len(xl) + 1)],
        "station_name": xl["名称"],
        "ultra_fast_count": xl["充电桩类型和数量"].apply(lambda t: count_of(t, "ultra")),
        "fast_count": xl["充电桩类型和数量"].apply(lambda t: count_of(t, "fast")),
        "slow_count": xl["充电桩类型和数量"].apply(lambda t: count_of(t, "slow")),
        "voltage_spec": xl["电压"].astype(str),
        "max_power_kw": powers.apply(lambda p: max(p) if p else np.nan),
        "min_power_kw": powers.apply(lambda p: min(p) if p else np.nan),
        "tariff_segments_json": xl["电价"].apply(_parse_tariff_segments),
    })
    out["total_chargers"] = (out["ultra_fast_count"] + out["fast_count"]
                             + out["slow_count"])
    print(f"    {len(out)} 个站点（超快充 {out['ultra_fast_count'].sum()} / "
          f"快充 {out['fast_count'].sum()} / 慢充 {out['slow_count'].sum()} 桩）")
    return out


# ---------------------------------------------------------------------------
# 表 6：深圳 ST-EVCDP 站点小时表（可选）
# ---------------------------------------------------------------------------

def build_shenzhen_hourly() -> pd.DataFrame | None:
    if not STEVCDP_DIR.exists():
        print("[6/6] 深圳站点小时表：源目录缺失，跳过")
        return None
    print("[6/6] 深圳 ST-EVCDP 站点小时表 ...")
    time_df = pd.read_csv(STEVCDP_DIR / "time.csv")
    ts = pd.to_datetime(time_df[["year", "month", "day", "hour", "minute", "second"]])

    def melt(name: str, value_name: str, how: str) -> pd.DataFrame:
        df = pd.read_csv(STEVCDP_DIR / f"{name}.csv")
        df = df.drop(columns=["timestamp"])
        df.index = ts
        hourly = df.resample("1h").sum() if how == "sum" else df.resample("1h").mean()
        long = hourly.reset_index().melt(
            id_vars="index", var_name="zone_id", value_name=value_name)
        return long.rename(columns={"index": "timestamp"})

    vol = melt("volume", "volume_kwh", "sum")
    occ = melt("occupancy", "occupied_chargers_mean", "mean")
    prc = melt("price", "price_cny_kwh_mean", "mean")
    out = vol.merge(occ, on=["timestamp", "zone_id"]).merge(
        prc, on=["timestamp", "zone_id"])
    out["source"] = "st_evcdp_shenzhen_5min_to_hourly"
    num_cols = ["volume_kwh", "occupied_chargers_mean", "price_cny_kwh_mean"]
    out[num_cols] = out[num_cols].round(4)
    print(f"    {len(out)} 行（{out['zone_id'].nunique()} 个片区 × 小时）")
    return out


# ---------------------------------------------------------------------------
# Manifest 与 README
# ---------------------------------------------------------------------------

def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def write_manifest(files: dict[str, Path], sources: dict[str, str]) -> Path:
    manifest = {
        "dataset": "碳交易-绿证数据集 (carbon_green_cert_dataset)",
        "version": "1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "task_reference": "任务书标准数据集③：碳交易-绿证数据集（标注充电行为对应绿电占比）",
        "green_cert_rule": "1 绿证 = 1 MWh 绿电（中国绿证口径），阈值 green_ratio >= 0.50",
        "green_label_method": {
            "real_sessions": "NESO 发电结构 (wind+solar+hydro)/100，30min 槽位区间均值",
            "sim_sessions": "华东典型日负荷曲线 + 上海6月电力结构，逐秒能量加权",
        },
        "outputs": {
            name: {"path": str(p.relative_to(PROJECT_ROOT)), "sha256": _sha256(p),
                   "bytes": p.stat().st_size}
            for name, p in files.items()
        },
        "input_sources": sources,
    }
    path = OUT_DIR / "dataset_manifest.json"
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


README_TEXT = """# 碳交易-绿证数据集 (v1.0)

对应任务书标准数据集③：整合绿证交易记录、企业（运营主体）碳排放报告，
**标注充电行为对应绿电占比**；同时附带峰谷时段标签（与数据集①口径互通）。

## 数据表

| 文件 | 内容 | 关键标注 |
|---|---|---|
| charging_sessions_green_labeled.csv | 真实充电会话（UK GridCharge 2022-12） | green_ratio / ci_g_per_kwh / co2_kg / green_cert_eligible / period_label |
| simulated_sessions_green_labeled.csv | 四场景仿真会话（episode 级，上海口径） | 同上 |
| green_cert_records.csv | 绿证交易记录（VPP 聚合商 × 日） | cert_id（SHA-256 确定性）、certs_issued、carryover_kwh |
| operator_carbon_report.csv | 运营主体碳排放报告（2022-12） | co2_kg、green_share_pct、scope2_intensity_g_per_kwh |
| station_profiles_shanghai.csv | 上海 150 站点画像 | 桩型数量、功率、分时电价（JSON 分段） |
| shenzhen_station_hourly.csv | 深圳 ST-EVCDP 片区小时级 | volume_kwh、occupancy、price |
| dataset_manifest.json | SHA-256 数据溯源清单 | 与 trust 层 InputManifest 口径一致 |

## 绿电占比标注方法

- **真实会话**：NESO 30min 发电结构，green_ratio = (wind+solar+hydro)/100，
  会话跨越的全部 30min 槽位取区间均值（prefix-sum 精确计算）。
- **仿真会话**：上海 6 月电力结构（Total 80.9 / Wind 2.9 / Solar 0.9 GWh）+
  华东电网典型日负荷曲线（项目内 compute_load_profile_hourly 既有口径），
  光伏 6-18 时正弦钟形、风电全天平稳，episode 内逐秒充电能量加权。
- **碳强度**：真实会话用 UK 官方 30min CI；仿真会话用生命周期口径
  ci = g×19.7 + (1-g)×689.4 g/kWh（华东残差电源加权 CEF，见 `docs/archive/AGENTS.md`（历史参考））。

## 绿证规则

1 张绿证 = 1 MWh 绿电（中国绿证口径）。会话绿电占比 ≥ 50% 判定为
可核发绿证的绿色充电行为；核发主体为 VPP 聚合商，按日聚合全部合格
会话的绿电量核发整证，不足 1 MWh 的余量逐日结转（carryover_kwh）。
cert_id 为 SHA-256 确定性 ID，可复算防双重计算（与
credit/anti_double_count 同口径）。

## 复现

```bash
python scripts/build_carbon_green_cert_dataset.py
```
"""


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    files: dict[str, Path] = {}

    real = build_real_sessions()
    p = OUT_DIR / "charging_sessions_green_labeled.csv"
    real.to_csv(p, index=False)
    files["charging_sessions_green_labeled"] = p

    sim = build_sim_sessions()
    p = OUT_DIR / "simulated_sessions_green_labeled.csv"
    sim.to_csv(p, index=False)
    files["simulated_sessions_green_labeled"] = p

    certs = build_green_certs(real)
    p = OUT_DIR / "green_cert_records.csv"
    certs.to_csv(p, index=False)
    files["green_cert_records"] = p

    report = build_operator_report(real)
    p = OUT_DIR / "operator_carbon_report.csv"
    report.to_csv(p, index=False)
    files["operator_carbon_report"] = p

    sh = build_shanghai_stations()
    if sh is not None:
        p = OUT_DIR / "station_profiles_shanghai.csv"
        sh.to_csv(p, index=False)
        files["station_profiles_shanghai"] = p

    sz = build_shenzhen_hourly()
    if sz is not None:
        p = OUT_DIR / "shenzhen_station_hourly.csv"
        sz.to_csv(p, index=False)
        files["shenzhen_station_hourly"] = p

    readme = OUT_DIR / "README.md"
    readme.write_text(README_TEXT, encoding="utf-8")

    sources = {
        "gridcharge_sessions": str(SESSIONS_CSV.relative_to(PROJECT_ROOT)),
        "uk_carbon_intensity": str(CI_CSV.relative_to(PROJECT_ROOT)),
        "neso_genmix": str(GENMIX_CSV.relative_to(PROJECT_ROOT)),
        "simulation_4scenario": "data/EV_Dataset_{Office,Residential,Commercial,Highway}.csv",
        "shanghai_stations_xlsx": str(SHANGHAI_XLSX) if sh is not None else "N/A (skipped)",
        "st_evcdp_shenzhen": str(STEVCDP_DIR) if sz is not None else "N/A (skipped)",
    }
    manifest_path = write_manifest(files, sources)

    print("\n" + "=" * 60)
    print("碳交易-绿证数据集构建完成")
    print(f"输出目录: {OUT_DIR.relative_to(PROJECT_ROOT)}")
    for name, path in files.items():
        print(f"  - {path.name}  ({path.stat().st_size / 1024:.0f} KB)")
    print(f"  - {manifest_path.name}")
    print(f"  - {readme.name}")
    print("=" * 60)


if __name__ == "__main__":
    main()
