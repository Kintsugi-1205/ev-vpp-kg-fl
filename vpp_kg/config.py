"""Runtime paths for the vpp_kg package.

The package is deliberately self-contained.  The only permitted path outside
the artifact root is the repository's datasets directory, which is read-only from the
perspective of the runtime.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parent
REPOSITORY_ROOT = PACKAGE_ROOT.parent
DATASET_ROOT = REPOSITORY_ROOT / "datasets"
ARTIFACT_ROOT = REPOSITORY_ROOT / "artifacts" / "kgv4"
# Kept as a compatibility alias for existing KGv4 schema-facing callers.
KGV4_ROOT = ARTIFACT_ROOT


def _resolved(path: Path) -> Path:
    return path.expanduser().resolve()


def assert_dataset_path(path: Path) -> Path:
    candidate = _resolved(path)
    allowed = _resolved(DATASET_ROOT)
    if candidate != allowed and allowed not in candidate.parents:
        raise ValueError(f"KGv4 can only read datasets/: {candidate}")
    return candidate


def assert_internal_path(path: Path) -> Path:
    candidate = _resolved(path)
    allowed = _resolved(ARTIFACT_ROOT)
    if candidate != allowed and allowed not in candidate.parents:
        raise ValueError(f"vpp_kg output must remain inside artifacts/kgv4/: {candidate}")
    return candidate


@dataclass(frozen=True)
class RuntimeConfig:
    dataset_root: Path = DATASET_ROOT
    output_root: Path = ARTIFACT_ROOT / "runs"
    checkpoint_root: Path = ARTIFACT_ROOT / "checkpoints"
    seed: int = 20260814
    epsilon: float = 8.0
    delta: float = 1e-5

    def __post_init__(self) -> None:
        dataset = assert_dataset_path(self.dataset_root)
        output = assert_internal_path(self.output_root)
        checkpoints = assert_internal_path(self.checkpoint_root)
        object.__setattr__(self, "dataset_root", dataset)
        object.__setattr__(self, "output_root", output)
        object.__setattr__(self, "checkpoint_root", checkpoints)

    @classmethod
    def default(cls) -> "RuntimeConfig":
        config = cls()
        config.output_root.mkdir(parents=True, exist_ok=True)
        config.checkpoint_root.mkdir(parents=True, exist_ok=True)
        return config

    def dataset(self, *parts: str) -> Path:
        return assert_dataset_path(self.dataset_root.joinpath(*parts))

    def output(self, *parts: str) -> Path:
        path = assert_internal_path(self.output_root.joinpath(*parts))
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def checkpoint(self, *parts: str) -> Path:
        path = assert_internal_path(self.checkpoint_root.joinpath(*parts))
        path.parent.mkdir(parents=True, exist_ok=True)
        return path
