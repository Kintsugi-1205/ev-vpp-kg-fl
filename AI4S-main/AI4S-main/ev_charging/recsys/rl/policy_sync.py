"""Local-first policy sync for edge-cloud collaborative recommendation.

Keeps local inference fast by always reading the on-device policy artifact while
allowing a newer cloud-trained policy snapshot to replace it opportunistically.
"""
from __future__ import annotations

import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional


@dataclass(frozen=True)
class PolicySyncStatus:
    source: str
    synced_at: Optional[str]
    local_path: str
    cloud_path: Optional[str]


class EdgeCloudPolicySync:
    def __init__(
        self,
        local_path: str | Path,
        cloud_path: str | Path | None = None,
        bundled_path: str | Path | None = None,
    ):
        self._local_path = Path(local_path)
        self._cloud_path = Path(cloud_path) if cloud_path is not None else None
        self._bundled_path = Path(bundled_path) if bundled_path is not None else None
        self._local_path.parent.mkdir(parents=True, exist_ok=True)
        self._last_source = "local"
        self._last_synced_at: Optional[str] = None
        self._seed_local_if_missing()

    def _mark_synced(self, source: str) -> None:
        self._last_source = source
        self._last_synced_at = datetime.now(timezone.utc).isoformat()

    def _seed_local_if_missing(self) -> None:
        if self._local_path.exists():
            return
        if self._bundled_path is not None and self._bundled_path.exists():
            shutil.copy2(self._bundled_path, self._local_path)
            self._mark_synced("bundled")

    def refresh(self) -> PolicySyncStatus:
        self._seed_local_if_missing()
        if self._cloud_path is not None and self._cloud_path.exists():
            local_mtime = self._local_path.stat().st_mtime if self._local_path.exists() else 0.0
            cloud_mtime = self._cloud_path.stat().st_mtime
            if cloud_mtime > local_mtime:
                shutil.copy2(self._cloud_path, self._local_path)
                self._mark_synced("cloud")
        return self.status()

    def status(self) -> PolicySyncStatus:
        return PolicySyncStatus(
            source=self._last_source,
            synced_at=self._last_synced_at,
            local_path=str(self._local_path),
            cloud_path=str(self._cloud_path) if self._cloud_path is not None else None,
        )
