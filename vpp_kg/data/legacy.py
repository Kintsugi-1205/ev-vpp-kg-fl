"""Compatibility reader for the legacy grid KG JSON."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Iterable

import torch

from ..config import KGV4_ROOT, assert_internal_path
from ..contracts import CanonicalEntity, CanonicalRelation


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _get(value: Any, *names: str, default: Any = None) -> Any:
    if not isinstance(value, dict):
        return default
    for name in names:
        if name in value:
            return value[name]
    return default


def _items(value: Any) -> Iterable[tuple[str, Any]]:
    if isinstance(value, dict):
        return value.items()
    if isinstance(value, list):
        return ((str(index), item) for index, item in enumerate(value))
    return ()


class LegacyKGAdapter:
    def __init__(self, source: str | Path | None = None):
        default = KGV4_ROOT / "assets" / "legacy" / "grid_kg.json"
        self.source = assert_internal_path(Path(source) if source else default)
        if not self.source.is_file():
            raise FileNotFoundError(self.source)

    def load(self) -> tuple[list[CanonicalEntity], list[CanonicalRelation], dict[str, Any]]:
        payload = json.loads(self.source.read_text(encoding="utf-8"))
        source_hash = _hash_file(self.source)
        entities: list[CanonicalEntity] = []
        id_to_index: dict[str, int] = {}
        source_refs: dict[int, str] = {}
        target_refs: dict[int, str] = {}
        for index, raw in _items(payload.get("Entities", {})):
            raw = raw if isinstance(raw, dict) else {}
            entity_id = str(_get(raw, "id", "entity_id", default=f"entity_{index}"))
            attrs = dict(_get(raw, "attributes", "attrs", default={}) or {})
            for relation_id in attrs.get("src_relation_ids", []) or []:
                source_refs[int(relation_id)] = entity_id
            for relation_id in attrs.get("tar_relation_ids", []) or []:
                target_refs[int(relation_id)] = entity_id
            id_to_index[entity_id] = len(entities)
            entities.append(CanonicalEntity(
                entity_id=entity_id,
                entity_type=str(_get(raw, "type", "entity_type", default="UNKNOWN")).upper(),
                owner=str(attrs.pop("owner", "public")),
                attributes=attrs,
                source_hash=source_hash,
            ))

        # Events are stored in a separate legacy table.  They are first-class
        # KG nodes in v4 so OCCURS_AT/CHARGE_AT edges never become dangling.
        for index, raw in _items(payload.get("Events", {})):
            raw = raw if isinstance(raw, dict) else {}
            event_id = str(_get(raw, "id", "event_id", default=f"Event_{index}"))
            if event_id in id_to_index:
                continue
            attrs = dict(_get(raw, "attributes", "attrs", default={}) or {})
            for key, value in raw.items():
                if key not in {"id", "event_id", "attributes", "attrs", "type", "event_type"}:
                    attrs.setdefault(key, value)
            for relation_id in attrs.get("src_relation_ids", []) or []:
                source_refs[int(relation_id)] = event_id
            for relation_id in attrs.get("tar_relation_ids", []) or []:
                target_refs[int(relation_id)] = event_id
            id_to_index[event_id] = len(entities)
            entities.append(CanonicalEntity(
                entity_id=event_id,
                entity_type=str(_get(raw, "type", "event_type", default="EVENT")).upper(),
                owner="charging",
                attributes=attrs,
                source_hash=source_hash,
            ))

        entity_ids = [entity.entity_id for entity in entities]

        def resolve_endpoint(value: Any) -> str:
            text = str(value)
            try:
                index = int(text)
            except (TypeError, ValueError):
                return text
            return entity_ids[index] if 0 <= index < len(entity_ids) else text

        relations: list[CanonicalRelation] = []
        known_ids: set[int] = set()
        relation_types = list(payload.get("RelationType", []) or [])
        for relation_key, raw in _items(payload.get("Relations", {})):
            raw = raw if isinstance(raw, dict) else {}
            raw_relation_id = _get(raw, "id", "relation_id", default=relation_key)
            # Entity reference arrays use the JSON relation-table key.  The
            # legacy object itself often stores a content hash as `id`, so the
            # key is the canonical numeric ID whenever it is numeric.
            try:
                relation_id: int | str = int(relation_key)
            except (TypeError, ValueError):
                try:
                    relation_id = int(raw_relation_id)
                except (TypeError, ValueError):
                    relation_id = str(raw_relation_id)
            try:
                numeric_id = int(relation_id)
            except (TypeError, ValueError):
                numeric_id = None
            raw_source = _get(raw, "src", "source", "source_id", "head", default=None)
            raw_target = _get(raw, "tar", "target", "target_id", "tail", default=None)
            source = resolve_endpoint(source_refs.get(numeric_id, raw_source if raw_source is not None else "UNKNOWN"))
            target = resolve_endpoint(target_refs.get(numeric_id, raw_target if raw_target is not None else "UNKNOWN"))
            relation_type = str(_get(raw, "type", "relation_type", "label", default="UNKNOWN"))
            relations.append(CanonicalRelation(relation_id, source, target, relation_type, source_hash=source_hash))
            if numeric_id is not None:
                known_ids.add(numeric_id)

        # The legacy generator placed relation IDs on entities before it wrote
        # every relation object.  Reconstruct those missing edges so the v4
        # graph has a complete, auditable edge table.
        missing = sorted((set(source_refs) | set(target_refs)) - known_ids)
        for relation_id in missing:
            source = source_refs.get(relation_id, "UNKNOWN")
            target = target_refs.get(relation_id, "UNKNOWN")
            relation_type = relation_types[relation_id % len(relation_types)] if relation_types else "UNKNOWN"
            relations.append(CanonicalRelation(relation_id, source, target, relation_type, source_hash=source_hash))

        metadata = {
            "schema_version": "kgv4-legacy-kg-adapter-1.0",
            "source": str(self.source),
            "source_hash": source_hash,
            "missing_relations_repaired": len(missing),
            "legacy_relation_types": relation_types,
        }
        return entities, relations, metadata

    def tensor_graph(self) -> dict[str, Any]:
        entities, relations, metadata = self.load()
        node_ids = [entity.entity_id for entity in entities]
        node_types = [entity.entity_type for entity in entities]
        node_index = {node_id: index for index, node_id in enumerate(node_ids)}
        relation_names = sorted({relation.relation_type for relation in relations})
        relation_index = {name: index for index, name in enumerate(relation_names)}
        src: list[int] = []
        dst: list[int] = []
        types: list[int] = []
        for relation in relations:
            if relation.source_id not in node_index or relation.target_id not in node_index:
                continue
            src.append(node_index[relation.source_id])
            dst.append(node_index[relation.target_id])
            types.append(relation_index[relation.relation_type])
        edge_index = torch.tensor([src, dst], dtype=torch.long)
        edge_type = torch.tensor(types, dtype=torch.long)
        return {
            "node_ids": node_ids,
            "node_types": node_types,
            "edge_index": edge_index,
            "edge_type": edge_type,
            "edge_weight": torch.ones(len(src), dtype=torch.float32),
            "relation_types": relation_names,
            "entities": entities,
            "relations": relations,
            "metadata": metadata,
        }


def load_legacy_kg(source: str | Path | None = None) -> dict[str, Any]:
    return LegacyKGAdapter(source).tensor_graph()
