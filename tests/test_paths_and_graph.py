from pathlib import Path

import pytest

from vpp_kg.config import RuntimeConfig, assert_dataset_path
from vpp_kg.data.legacy import LegacyKGAdapter
from vpp_kg.graph import build_graph_snapshot, validate_graph


def test_dataset_boundary_rejects_non_dataset_path():
    assert_dataset_path(Path("datasets"))
    with pytest.raises(ValueError):
        assert_dataset_path(Path("kgv3"))


def test_legacy_graph_is_repaired_and_indexed():
    entities, relations, metadata = LegacyKGAdapter().load()
    entity_ids = {entity.entity_id for entity in entities}
    assert metadata["missing_relations_repaired"] > 0
    assert relations
    assert all(relation.source_id in entity_ids and relation.target_id in entity_ids for relation in relations)
    snapshot = build_graph_snapshot()
    validate_graph(snapshot)
    assert snapshot.edge_index.shape[1] == len(relations)
