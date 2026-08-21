import hashlib
import json
from datetime import datetime, timezone
from dataclasses import dataclass, field, asdict
from typing import Optional, Union

@dataclass
class DataSourceEntry:
    """Single input data source record."""
    source_name: str       # e.g., "NASA_POWER", "electricitymap", "EV_Dataset_Office"
    source_type: str       # "api", "file", "config", "computed"
    fetch_url: str         # URL or file path
    fetch_time: str        # ISO 8601 timestamp
    data_hash: str         # SHA-256 of raw data
    data_size_bytes: int   # Size of raw data
    metadata: dict = field(default_factory=dict)  # Extra info (e.g., API response code)

@dataclass
class InputManifest:
    """Complete provenance record for one accounting run."""
    accounting_date: str
    created_at: str  # ISO 8601
    manifest_hash: str  # SHA-256 of the manifest content (computed)
    grid_region: str = "cn-east-shanghai"
    data_sources: list = field(default_factory=list)
    config_hash: str = ""  # SHA-256 of config/params.yaml used
    calc_version: str = ""  # git commit hash of the calculation code

    def add_source(self, entry: DataSourceEntry) -> None:
        self.data_sources.append(asdict(entry))

    def compute_hash(self) -> str:
        """Compute SHA-256 hash of the manifest content."""
        content = json.dumps({
            'accounting_date': self.accounting_date,
            'data_sources': self.data_sources,
            'config_hash': self.config_hash,
        }, sort_keys=True)
        return hashlib.sha256(content.encode()).hexdigest()

    def to_json(self) -> str:
        self.manifest_hash = self.compute_hash()
        return json.dumps(asdict(self), indent=2, ensure_ascii=False)

    @classmethod
    def from_json(cls, json_str: str) -> 'InputManifest':
        data = json.loads(json_str)
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})

def hash_data(data: Union[bytes, str]) -> str:
    """Compute SHA-256 hash of data."""
    if isinstance(data, str):
        data = data.encode()
    return hashlib.sha256(data).hexdigest()

def hash_file(filepath: str) -> str:
    """Compute SHA-256 hash of a file."""
    h = hashlib.sha256()
    with open(filepath, 'rb') as f:
        for chunk in iter(lambda: f.read(8192), b''):
            h.update(chunk)
    return h.hexdigest()

def create_manifest(accounting_date: str, grid_region: str = "cn-east-shanghai") -> InputManifest:
    """Factory function to create a new InputManifest with current timestamp."""
    return InputManifest(
        accounting_date=accounting_date,
        created_at=datetime.now(timezone.utc).isoformat(),
        manifest_hash="",  # computed on to_json()
        grid_region=grid_region,
    )
