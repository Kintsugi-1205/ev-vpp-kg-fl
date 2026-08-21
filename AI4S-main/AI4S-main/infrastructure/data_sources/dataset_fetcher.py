"""真实公开数据集拉取服务（生产级）。

职责：
- 从 Hugging Face GridCharge、UK NESO Carbon Intensity API、NASA POWER API
  拉取真实原始数据；
- 多线程分块下载（适配 Apple Silicon 多核）；
- 对每个产物记录来源 URL、抓取时间、字节数和 SHA-256；
- 从不伪造缺失观测，缺失即报错。

接口：
    DatasetFetcher(raw_dir, regions, max_files_per_region, threads)
    fetcher.fetch() -> FetchResult
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pandas as pd
import requests

# 允许通过环境变量覆盖 HF 端点（例如国内网络使用 hf-mirror.com）。
# 未设置时回退到官方 huggingface.co。
_HF_BASE = os.getenv("HF_ENDPOINT_BASE", "https://huggingface.co")
HF_API = f"{_HF_BASE}/api/datasets/djordjebatic/GridCharge/tree/main"
HF_RESOLVE = f"{_HF_BASE}/datasets/djordjebatic/GridCharge/resolve/main/"
NESO_API = "https://api.carbonintensity.org.uk"
NASA_API = "https://power.larc.nasa.gov/api/temporal/hourly/point"

DEFAULT_REGION = "City of Edinburgh"
DEFAULT_LAT = 55.95
DEFAULT_LON = -3.18


class DatasetFetchError(RuntimeError):
    """数据拉取失败（网络错误、空数据、无有效时间戳等）。"""


@dataclass
class ArtifactRecord:
    """单个已下载产物的元数据。"""
    url: str
    path: str
    bytes: int
    sha256: str
    rows: int | None = None
    cached: bool = False


@dataclass
class FetchResult:
    """一次拉取任务的结果。"""
    retrieved_at_utc: str
    regions: list[str]
    date_range: dict[str, str]
    artifacts: list[dict[str, Any]]
    acceleration: dict[str, Any]
    manifest: dict[str, Any] = field(default_factory=dict)

    def save_manifest(self, raw_dir: Path) -> Path:
        self.manifest = {
            "retrieved_at_utc": self.retrieved_at_utc,
            "regions": self.regions,
            "date_range": self.date_range,
            "acceleration": self.acceleration,
            "artifacts": self.artifacts,
        }
        manifest_path = raw_dir / "manifest.json"
        manifest_path.write_text(
            json.dumps(self.manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return manifest_path


class DatasetFetcher:
    """从真实公开数据源拉取数据集并生成可审计的 SHA-256 清单。"""

    def __init__(
        self,
        raw_dir: Path,
        regions: list[str] | None = None,
        max_files_per_region: int = 3,
        threads: int | None = None,
        latitude: float = DEFAULT_LAT,
        longitude: float = DEFAULT_LON,
    ) -> None:
        if not isinstance(raw_dir, Path):
            raw_dir = Path(raw_dir)
        self.raw_dir = raw_dir
        self.regions = regions or [DEFAULT_REGION]
        self.max_files_per_region = max(0, max_files_per_region)
        self.threads = threads if threads and threads > 0 else max(1, (os.cpu_count() or 2) - 1)
        self.latitude = latitude
        self.longitude = longitude

    # ── 内部工具 ──────────────────────────────────────────────────────────
    @staticmethod
    def _sha256(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    @staticmethod
    def _get_json(url: str, timeout: int = 60) -> Any:
        try:
            response = requests.get(url, timeout=timeout)
            response.raise_for_status()
            return response.json()
        except requests.RequestException as exc:
            raise DatasetFetchError(f"GET {url} 失败: {exc}") from exc

    def _download(self, url: str, destination: Path, timeout: int = 120) -> dict[str, Any]:
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists() and destination.stat().st_size > 0:
            return {
                "url": url,
                "path": str(destination),
                "bytes": destination.stat().st_size,
                "sha256": self._sha256(destination),
                "cached": True,
            }
        temporary = destination.with_suffix(destination.suffix + ".part")
        try:
            with requests.get(url, stream=True, timeout=timeout) as response:
                response.raise_for_status()
                with temporary.open("wb") as handle:
                    for chunk in response.iter_content(chunk_size=1024 * 1024):
                        if chunk:
                            handle.write(chunk)
        except requests.RequestException as exc:
            raise DatasetFetchError(f"下载 {url} 失败: {exc}") from exc
        temporary.replace(destination)
        return {
            "url": url,
            "path": str(destination),
            "bytes": destination.stat().st_size,
            "sha256": self._sha256(destination),
            "cached": False,
        }

    # ── GridCharge ────────────────────────────────────────────────────────
    def _gridcharge_files(self, region: str) -> list[str]:
        payload = self._get_json(HF_API + "?recursive=true&expand=false")
        prefix = f"carbon_mix/{region}/sessions_mix/"
        return sorted(
            item["path"]
            for item in payload
            if item.get("type") == "file"
            and item.get("path", "").startswith(prefix)
            and item["path"].endswith(".csv")
        )

    def download_gridcharge(self, region: str) -> list[dict[str, Any]]:
        paths = self._gridcharge_files(region)
        if not paths:
            raise DatasetFetchError(f"region={region!r} 没有可用的 GridCharge 会话文件")
        selected = paths[: self.max_files_per_region] if self.max_files_per_region > 0 else paths
        region_dir = self.raw_dir / "gridcharge" / region
        jobs: list[tuple[str, Path]] = []
        for remote_path in selected:
            relative = remote_path.split(f"carbon_mix/{region}/", 1)[1]
            destination = region_dir / relative
            url = HF_RESOLVE + quote(remote_path, safe="/")
            jobs.append((url, destination))

        infrastructure_remote = f"carbon_mix/{region}/charging_infrastructure.csv"
        infrastructure_destination = self.raw_dir / "gridcharge" / region / "charging_infrastructure.csv"
        jobs.append((HF_RESOLVE + quote(infrastructure_remote, safe="/"), infrastructure_destination))

        results: list[dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=max(1, min(self.threads, len(jobs)))) as pool:
            futures = [pool.submit(self._download, url, destination) for url, destination in jobs]
            for future in as_completed(futures):
                results.append(future.result())
        return sorted(results, key=lambda row: row["path"])

    def gridcharge_date_range(self, paths: list[dict[str, Any]]) -> tuple[date, date]:
        minimum: pd.Timestamp | None = None
        maximum: pd.Timestamp | None = None
        for row in paths:
            source_path = Path(row["path"])
            if source_path.name == "charging_infrastructure.csv":
                continue
            frame = pd.read_csv(source_path, usecols=["Timestamp"], parse_dates=["Timestamp"])
            values = pd.to_datetime(frame["Timestamp"], utc=True).dropna()
            if values.empty:
                continue
            low, high = values.min(), values.max()
            minimum = low if minimum is None or low < minimum else minimum
            maximum = high if maximum is None or high > maximum else maximum
        if minimum is None or maximum is None:
            raise DatasetFetchError("下载的 GridCharge 文件没有有效时间戳")
        return minimum.date(), maximum.date()

    # ── NESO ──────────────────────────────────────────────────────────────
    def _fetch_neso_chunk(self, start: date, end: date) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        start_iso = f"{start.isoformat()}T00:00Z"
        end_iso = f"{end.isoformat()}T23:30Z"
        intensity = self._get_json(f"{NESO_API}/intensity/{start_iso}/{end_iso}").get("data", [])
        generation = self._get_json(f"{NESO_API}/generation/{start_iso}/{end_iso}").get("data", [])

        ci_rows: list[dict[str, Any]] = []
        for item in intensity:
            values = item.get("intensity", {})
            ci_rows.append({
                "timestamp": item.get("from"),
                "intensity_actual": values.get("actual"),
                "intensity_forecast": values.get("forecast"),
                "ci_index": values.get("index"),
            })

        mix_rows: list[dict[str, Any]] = []
        for item in generation:
            row = {"timestamp": item.get("from")}
            for fuel in item.get("generationmix", []):
                row[f"fuel_{fuel.get('fuel', 'unknown')}"] = fuel.get("perc")
            mix_rows.append(row)
        return ci_rows, mix_rows

    def fetch_neso(self, start: date, end: date) -> list[dict[str, Any]]:
        chunks: list[tuple[date, date]] = []
        cursor = start
        while cursor <= end:
            chunk_end = min(cursor + timedelta(days=13), end)
            chunks.append((cursor, chunk_end))
            cursor = chunk_end + timedelta(days=1)

        ci_rows: list[dict[str, Any]] = []
        mix_rows: list[dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=max(1, min(self.threads, len(chunks)))) as pool:
            futures = [pool.submit(self._fetch_neso_chunk, a, b) for a, b in chunks]
            for future in as_completed(futures):
                ci, mix = future.result()
                ci_rows.extend(ci)
                mix_rows.extend(mix)

        ci = pd.DataFrame(ci_rows).drop_duplicates("timestamp").sort_values("timestamp")
        mix = pd.DataFrame(mix_rows).drop_duplicates("timestamp").sort_values("timestamp")
        neso_dir = self.raw_dir / "neso"
        neso_dir.mkdir(parents=True, exist_ok=True)
        ci_path = neso_dir / "neso_carbon_intensity.csv"
        mix_path = neso_dir / "neso_generation_mix.csv"
        ci.to_csv(ci_path, index=False)
        mix.to_csv(mix_path, index=False)
        return [
            {"url": f"{NESO_API}/intensity/...", "path": str(ci_path),
             "bytes": ci_path.stat().st_size, "sha256": self._sha256(ci_path), "rows": len(ci)},
            {"url": f"{NESO_API}/generation/...", "path": str(mix_path),
             "bytes": mix_path.stat().st_size, "sha256": self._sha256(mix_path), "rows": len(mix)},
        ]

    # ── NASA ──────────────────────────────────────────────────────────────
    def fetch_nasa(self, start: date, end: date) -> dict[str, Any]:
        params = {
            "start": start.strftime("%Y%m%d"),
            "end": end.strftime("%Y%m%d"),
            "latitude": self.latitude,
            "longitude": self.longitude,
            "community": "RE",
            "parameters": "WS10M,WS50M,WD10M,ALLSKY_SFC_SW_DWN,CLRSKY_SFC_SW_DWN,T2M,RH2M,PS,CLOUD_AMT",
            "format": "JSON",
        }
        try:
            response = requests.get(NASA_API, params=params, timeout=180)
            response.raise_for_status()
            payload = response.json()
        except requests.RequestException as exc:
            raise DatasetFetchError(f"NASA POWER 请求失败: {exc}") from exc

        parameter = payload.get("properties", {}).get("parameter", {})
        frame = pd.DataFrame(parameter)
        if frame.empty:
            raise DatasetFetchError("NASA POWER 未返回任何气象数据行")
        frame.index = pd.to_datetime(frame.index, format="%Y%m%d%H", utc=True)
        frame.index.name = "timestamp"
        frame = frame.replace(-999, pd.NA).reset_index()
        nasa_dir = self.raw_dir / "nasa"
        nasa_dir.mkdir(parents=True, exist_ok=True)
        path = nasa_dir / "nasa_weather_hourly.csv"
        frame.to_csv(path, index=False)
        return {"url": response.url, "path": str(path), "bytes": path.stat().st_size,
                "sha256": self._sha256(path), "rows": len(frame)}

    # ── 编排 ──────────────────────────────────────────────────────────────
    def fetch(self) -> FetchResult:
        """执行完整拉取流程，返回结果并保存 manifest.json。"""
        self.raw_dir.mkdir(parents=True, exist_ok=True)

        grid_rows: list[dict[str, Any]] = []
        for region in self.regions:
            grid_rows.extend(self.download_gridcharge(region))

        start, end = self.gridcharge_date_range(grid_rows)
        neso_rows = self.fetch_neso(start, end)
        nasa_row = self.fetch_nasa(start, end)

        result = FetchResult(
            retrieved_at_utc=datetime.now(timezone.utc).isoformat(),
            regions=self.regions,
            date_range={"start": start.isoformat(), "end": end.isoformat()},
            artifacts=grid_rows + neso_rows + [nasa_row],
            acceleration={
                "host": sys.platform,
                "cpu_count": os.cpu_count(),
                "threads": self.threads,
                "mps_available": False,
            },
        )
        result.save_manifest(self.raw_dir)
        return result
