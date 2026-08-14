from pathlib import Path

import pytest

from vpp_kg.config import ARTIFACT_ROOT, DATASET_ROOT, RuntimeConfig, assert_internal_path


def test_active_runtime_lives_in_vpp_kg_and_artifacts_are_external() -> None:
    repository_root = Path(__file__).resolve().parents[1]
    assert (repository_root / "vpp_kg").is_dir()
    assert not (repository_root / "KGv4").exists()
    assert ARTIFACT_ROOT == repository_root / "artifacts" / "kgv4"


def test_runtime_outputs_are_confined_to_artifact_root() -> None:
    config = RuntimeConfig(
        dataset_root=DATASET_ROOT,
        output_root=ARTIFACT_ROOT / "runs" / "structure-test",
        checkpoint_root=ARTIFACT_ROOT / "checkpoints" / "structure-test",
    )
    assert config.output_root.is_relative_to(ARTIFACT_ROOT)
    assert config.checkpoint_root.is_relative_to(ARTIFACT_ROOT)
    with pytest.raises(ValueError):
        assert_internal_path(Path(__file__).resolve().parents[1] / "archive")


def test_dataset_files_stay_below_git_single_file_limit() -> None:
    repository_root = Path(__file__).resolve().parents[1]
    dataset_root = repository_root / "datasets"
    oversized = [path for path in dataset_root.rglob("*") if path.is_file() and path.stat().st_size > 100_000_000]
    assert not oversized, f"dataset files exceed 100 MB: {oversized}"
    source_root = dataset_root / "source"
    oversized_source = [path for path in source_root.rglob("*") if path.is_file() and path.stat().st_size > 25_000_000]
    assert not oversized_source, f"source dataset files exceed 25,000,000 bytes: {oversized_source}"
    oversized_shards = [path for path in source_root.rglob("*.part-*.csv") if path.stat().st_size > 25_000_000]
    assert not oversized_shards, f"dataset shards exceed 25,000,000 bytes: {oversized_shards}"
