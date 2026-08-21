"""真实数据集预处理服务（生产级）。

职责：
- 将真实充电时序清洗为会话级数据；
- 构建 30 分钟统一的碳强度/发电结构/气象建模表；
- 多线程解析（适配 Apple Silicon 多核）；
- 对每个产物记录 SHA-256 和覆盖率。

接口：
    DatasetPreprocessor(raw_dir, processed_dir, region, threads)
    preprocessor.process() -> PreprocessResult
"""
from __future__ import annotations

import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd


class PreprocessError(RuntimeError):
    """预处理失败（缺列、缺文件、无有效会话等）。"""


@dataclass
class PreprocessResult:
    """一次预处理任务的结果。"""
    sessions: dict[str, object]
    unified: dict[str, object]
    acceleration: dict[str, object]
    manifest: dict[str, object] = field(default_factory=dict)

    def save_manifest(self, processed_dir: Path) -> Path:
        self.manifest = {
            "sessions": self.sessions,
            "unified": self.unified,
            "acceleration": self.acceleration,
        }
        manifest_path = processed_dir / "manifest.json"
        manifest_path.write_text(
            json.dumps(self.manifest, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )
        return manifest_path


class DatasetPreprocessor:
    """清洗真实充电时序并构建统一建模表。"""

    def __init__(
        self,
        raw_dir: Path,
        processed_dir: Path,
        region: str = "City of Edinburgh",
        threads: int | None = None,
    ) -> None:
        self.raw_dir = Path(raw_dir)
        self.processed_dir = Path(processed_dir)
        self.region = region
        self.threads = threads if threads and threads > 0 else max(1, (os.cpu_count() or 2) - 1)

    @staticmethod
    def _sha256(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    @staticmethod
    def _duration_text(hours: float) -> str:
        seconds = max(1, int(round(hours * 3600)))
        return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"

    # ── 会话清洗 ──────────────────────────────────────────────────────────
    def normalize_trace(self, path: Path, region: str) -> pd.DataFrame:
        """将单个 GridCharge 轨迹文件清洗为会话记录。"""
        required = {"Timestamp", "Consumed", "Occupied"}
        frame = pd.read_csv(path)
        missing = required - set(frame.columns)
        if missing:
            raise PreprocessError(f"{path} 缺少列: {sorted(missing)}")
        frame["Timestamp"] = pd.to_datetime(frame["Timestamp"], utc=True, errors="coerce")
        frame["Consumed"] = pd.to_numeric(frame["Consumed"], errors="coerce")
        frame["Occupied"] = pd.to_numeric(frame["Occupied"], errors="coerce").fillna(0)
        frame = frame.dropna(subset=["Timestamp", "Consumed"]).sort_values("Timestamp").reset_index(drop=True)
        frame["active"] = frame["Occupied"] > 0
        frame["gap_minutes"] = frame["Timestamp"].diff().dt.total_seconds().div(60).fillna(30)
        frame["new_group"] = (
            (~frame["active"]) | (~frame["active"].shift(fill_value=False)) | (frame["gap_minutes"] > 31)
        )
        frame["group"] = frame["new_group"].cumsum()
        active = frame[frame["active"] & (frame["Consumed"] >= 0)].copy()
        empty = pd.DataFrame(
            columns=["Start", "Duration", "Consumed(kWh)", "CP ID", "Connector", "Region", "source_file"]
        )
        if active.empty:
            return empty

        records = []
        stem = path.stem
        cp_id, _, connector = stem.partition("_")
        for _, group in active.groupby("group", sort=True):
            start = group["Timestamp"].min()
            end = group["Timestamp"].max() + timedelta(minutes=30)
            energy = float(group["Consumed"].sum())
            if energy <= 0 or end <= start:
                continue
            records.append({
                "Start": start.isoformat(),
                "Duration": self._duration_text((end - start).total_seconds() / 3600),
                "Consumed(kWh)": energy,
                "CP ID": cp_id,
                "Connector": connector or "unknown",
                "Region": region,
                "source_file": str(path),
            })
        return pd.DataFrame(records)

    def build_sessions(self) -> Path:
        """并行清洗所有轨迹文件，输出会话级 CSV。"""
        paths = sorted((self.raw_dir / "gridcharge" / self.region / "sessions_mix").glob("*.csv"))
        if not paths:
            raise PreprocessError(f"没有原始 GridCharge 轨迹: {self.raw_dir / 'gridcharge' / self.region}")
        frames: list[pd.DataFrame] = []
        with ThreadPoolExecutor(max_workers=max(1, min(self.threads, len(paths)))) as pool:
            futures = [pool.submit(self.normalize_trace, path, self.region) for path in paths]
            for future in as_completed(futures):
                frames.append(future.result())
        sessions = pd.concat(frames, ignore_index=True)
        sessions["Start"] = pd.to_datetime(sessions["Start"], utc=True)
        sessions = (
            sessions.sort_values("Start")
            .drop_duplicates(subset=["Start", "CP ID", "Connector"])
            .reset_index(drop=True)
        )
        self.processed_dir.mkdir(parents=True, exist_ok=True)
        output = self.processed_dir / "real_gridcharge_sessions.csv"
        sessions.to_csv(output, index=False)
        return output

    # ── 统一表 ────────────────────────────────────────────────────────────
    @staticmethod
    def _resample_weather(raw: pd.DataFrame) -> pd.DataFrame:
        raw["timestamp"] = pd.to_datetime(raw["timestamp"], utc=True)
        raw = raw.sort_values("timestamp").set_index("timestamp")
        target = pd.date_range(
            raw.index.min().floor("30min"), raw.index.max().ceil("30min"), freq="30min", tz="UTC"
        )
        numeric = raw.apply(pd.to_numeric, errors="coerce")
        numeric = numeric.reindex(numeric.index.union(target)).interpolate(method="time").reindex(target)
        return numeric.reset_index().rename(columns={"index": "timestamp"})

    def build_unified(self) -> Path:
        """合并 NESO 碳强度/发电结构和 NASA 气象为统一建模表。"""
        carbon = pd.read_csv(self.raw_dir / "neso" / "neso_carbon_intensity.csv")
        mix = pd.read_csv(self.raw_dir / "neso" / "neso_generation_mix.csv")
        weather = pd.read_csv(self.raw_dir / "nasa" / "nasa_weather_hourly.csv")
        for frame in (carbon, mix, weather):
            frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True)
        carbon = carbon.dropna(subset=["timestamp"]).drop_duplicates("timestamp").sort_values("timestamp")
        mix = mix.dropna(subset=["timestamp"]).drop_duplicates("timestamp").sort_values("timestamp")
        weather = self._resample_weather(weather)
        unified = carbon.merge(mix, on="timestamp", how="left")
        unified = pd.merge_asof(
            unified.sort_values("timestamp"),
            weather.sort_values("timestamp"),
            on="timestamp",
            direction="nearest",
            tolerance=pd.Timedelta("30min"),
        )
        for column in ["fuel_wind", "fuel_solar", "fuel_hydro"]:
            if column not in unified:
                unified[column] = 0.0
        unified["renewable_pct"] = unified[["fuel_wind", "fuel_solar", "fuel_hydro"]].fillna(0).sum(axis=1)
        unified["hour"] = unified["timestamp"].dt.hour + unified["timestamp"].dt.minute / 60
        unified["hour_sin"] = np.sin(2 * np.pi * unified["hour"] / 24)
        unified["hour_cos"] = np.cos(2 * np.pi * unified["hour"] / 24)
        unified["day_of_week"] = unified["timestamp"].dt.dayofweek
        unified["dow_sin"] = np.sin(2 * np.pi * unified["day_of_week"] / 7)
        unified["dow_cos"] = np.cos(2 * np.pi * unified["day_of_week"] / 7)
        unified = unified.sort_values("timestamp").reset_index(drop=True)
        self.processed_dir.mkdir(parents=True, exist_ok=True)
        output = self.processed_dir / "real_uk_unified.csv"
        unified.to_csv(output, index=False)
        return output

    # ── 编排 ──────────────────────────────────────────────────────────────
    def process(self) -> PreprocessResult:
        sessions_path = self.build_sessions()
        unified_path = self.build_unified()
        session_df = pd.read_csv(sessions_path, parse_dates=["Start"])
        unified_df = pd.read_csv(unified_path, parse_dates=["timestamp"])

        result = PreprocessResult(
            sessions={
                "path": str(sessions_path),
                "rows": len(session_df),
                "sha256": self._sha256(sessions_path),
                "valid_energy_kwh": float(session_df["Consumed(kWh)"].sum()),
            },
            unified={
                "path": str(unified_path),
                "rows": len(unified_df),
                "sha256": self._sha256(unified_path),
                "actual_ci_coverage_pct": float(unified_df["intensity_actual"].notna().mean() * 100),
            },
            acceleration={"cpu_count": os.cpu_count(), "threads": self.threads},
        )
        result.save_manifest(self.processed_dir)
        return result
