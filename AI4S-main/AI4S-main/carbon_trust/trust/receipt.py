import hashlib
import json
from dataclasses import dataclass, field, asdict
from typing import Optional

@dataclass
class IntermediateCheckpoint:
    """Checkpoint at a key calculation step."""
    step_name: str
    input_hash: str
    output_hash: str
    timestamp: str

@dataclass
class CalculationReceipt:
    """Complete record of a calculation run for verification."""
    receipt_id: str           # Unique ID for this receipt
    accounting_date: str
    input_manifest_hash: str  # Links to InputManifest
    config_hash: str          # SHA-256 of config used
    calc_version: str         # git commit hash
    parameters_snapshot: dict # All parameters used (copy of config values)
    result_summary: dict      # Key result metrics
    intermediate_checkpoints: list = field(default_factory=list)
    result_hash: str = ""     # SHA-256 of final results

    def add_checkpoint(self, step_name: str, input_data, output_data) -> None:
        """Add an intermediate calculation checkpoint."""
        inp_hash = hashlib.sha256(
            json.dumps(input_data, sort_keys=True, default=str).encode()
        ).hexdigest()
        out_hash = hashlib.sha256(
            json.dumps(output_data, sort_keys=True, default=str).encode()
        ).hexdigest()
        self.intermediate_checkpoints.append({
            'step_name': step_name,
            'input_hash': inp_hash,
            'output_hash': out_hash,
        })

    def compute_result_hash(self, results: list[dict]) -> str:
        """Compute hash of final results array."""
        content = json.dumps(results, sort_keys=True, default=str)
        self.result_hash = hashlib.sha256(content.encode()).hexdigest()
        return self.result_hash

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2, ensure_ascii=False)

    @classmethod
    def from_json(cls, json_str: str) -> 'CalculationReceipt':
        data = json.loads(json_str)
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})
