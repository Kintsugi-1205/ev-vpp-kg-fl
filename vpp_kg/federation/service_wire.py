"""Small JSON-over-gRPC codec used until generated protobuf bindings are added."""

from __future__ import annotations

import base64
import json
from typing import Any, Mapping

import torch


def dumps(value: Mapping[str, Any]) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def loads(value: bytes) -> dict[str, Any]:
    payload = json.loads(value.decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("RPC payload must be a JSON object")
    return payload


def encode_tensors(payload: Mapping[str, torch.Tensor]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for name, value in sorted(payload.items()):
        tensor = value.detach().cpu()
        result[name] = {"shape": list(tensor.shape), "dtype": str(tensor.dtype), "values": tensor.tolist()}
    return result


def decode_tensors(payload: Mapping[str, Any]) -> dict[str, torch.Tensor]:
    result: dict[str, torch.Tensor] = {}
    for name, row in payload.items():
        if not isinstance(row, Mapping) or "shape" not in row or "values" not in row:
            raise ValueError(f"invalid tensor wire value: {name}")
        tensor = torch.tensor(row["values"], dtype=torch.float32)
        if list(tensor.shape) != list(row["shape"]):
            raise ValueError(f"tensor shape mismatch: {name}")
        if not bool(torch.isfinite(tensor).all()):
            raise ValueError(f"non-finite tensor: {name}")
        result[str(name)] = tensor
    return result


def encode_bytes(value: bytes) -> str:
    return base64.b64encode(value).decode("ascii")


def decode_bytes(value: str) -> bytes:
    return base64.b64decode(value.encode("ascii"))
