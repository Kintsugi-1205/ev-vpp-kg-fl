"""Research-grade masked aggregation with signed messages and DP accounting."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import Mapping

import torch
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat


def _mask(seed: bytes, shape: torch.Size, dtype: torch.dtype) -> torch.Tensor:
    count = math.prod(shape)
    values = []
    counter = 0
    while len(values) < count:
        digest = hashlib.blake2b(seed + counter.to_bytes(8, "big"), digest_size=32).digest()
        for offset in range(0, len(digest), 4):
            values.append(int.from_bytes(digest[offset:offset + 4], "big", signed=False) / 2**32 - 0.5)
            if len(values) >= count:
                break
        counter += 1
    return torch.tensor(values, dtype=dtype).reshape(shape)


@dataclass
class SecureMessage:
    party_id: str
    round_index: int
    nonce: str
    payload: dict[str, torch.Tensor]
    sample_count: int
    signature: str
    task_id: str = ""
    model_version: str = ""
    graph_artifact_sha256: str = ""
    payload_sha256: str = ""
    round_id: str = ""


class SecureAggregator:
    def __init__(
        self,
        party_ids: list[str],
        threshold: int | None = None,
        seed: int = 20260814,
        nonce_path: str | Path | None = None,
    ):
        if len(party_ids) < 2:
            raise ValueError("secure aggregation needs at least two parties")
        self.party_ids = list(party_ids)
        self.threshold = threshold or max(2, math.ceil(2 * len(party_ids) / 3))
        self.seed = seed
        self._private = {party: Ed25519PrivateKey.generate() for party in party_ids}
        self._public = {party: private.public_key() for party, private in self._private.items()}
        self._nonce_path = Path(nonce_path) if nonce_path is not None else None
        self._nonce_lock = Lock()
        self._seen_nonces: set[str] = set()
        if self._nonce_path is not None and self._nonce_path.is_file():
            self._seen_nonces.update(value.strip() for value in self._nonce_path.read_text(encoding="utf-8").splitlines() if value.strip())

    def public_key_hex(self, party_id: str) -> str:
        if party_id not in self._public:
            raise ValueError(f"unknown party: {party_id}")
        return self._public[party_id].public_bytes(Encoding.Raw, PublicFormat.Raw).hex()

    def register_public_key(self, party_id: str, public_key_hex: str) -> None:
        if party_id not in self.party_ids:
            raise ValueError(f"unknown party: {party_id}")
        self._public[party_id] = Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_key_hex))

    def _pair_seed(self, left: str, right: str, round_index: int, name: str) -> bytes:
        ordered = "|".join(sorted((left, right)))
        return hashlib.sha256(f"{self.seed}|{ordered}|{round_index}|{name}".encode()).digest()

    def _message_bytes(
        self,
        party_id: str,
        round_index: int,
        nonce: str,
        payload: Mapping[str, torch.Tensor],
        sample_count: int,
        *,
        task_id: str = "",
        model_version: str = "",
        graph_artifact_sha256: str = "",
        payload_sha256: str = "",
        round_id: str = "",
    ) -> bytes:
        digest = {name: hashlib.sha256(value.detach().cpu().numpy().tobytes()).hexdigest() for name, value in sorted(payload.items())}
        return json.dumps({
            "party_id": party_id,
            "round": round_index,
            "nonce": nonce,
            "payload": digest,
            "sample_count": sample_count,
            "task_id": task_id,
            "model_version": model_version,
            "graph_artifact_sha256": graph_artifact_sha256,
            "payload_sha256": payload_sha256,
            "round_id": round_id,
        }, sort_keys=True).encode()

    def mask_update(
        self,
        party_id: str,
        round_index: int,
        update: Mapping[str, torch.Tensor],
        sample_count: int,
        *,
        task_id: str = "",
        model_version: str = "",
        graph_artifact_sha256: str = "",
        payload_sha256: str = "",
        round_id: str = "",
    ) -> SecureMessage:
        if party_id not in self.party_ids:
            raise ValueError(f"unknown party: {party_id}")
        if sample_count <= 0:
            raise ValueError("sample_count must be positive")
        # Weight before masking so pairwise masks cancel even when parties
        # contribute different numbers of aligned samples.
        masked = {name: value.detach().clone() * sample_count for name, value in update.items()}
        for other in self.party_ids:
            if other == party_id:
                continue
            for name, value in masked.items():
                delta = _mask(self._pair_seed(party_id, other, round_index, name), value.shape, value.dtype)
                masked[name] = masked[name] + delta if party_id < other else masked[name] - delta
        nonce = hashlib.sha256(f"{party_id}|{round_index}|{self.seed}|{task_id}|{round_id}".encode()).hexdigest()
        message_bytes = self._message_bytes(
            party_id,
            round_index,
            nonce,
            masked,
            sample_count,
            task_id=task_id,
            model_version=model_version,
            graph_artifact_sha256=graph_artifact_sha256,
            payload_sha256=payload_sha256,
            round_id=round_id,
        )
        signature = self._private[party_id].sign(message_bytes).hex()
        return SecureMessage(party_id, round_index, nonce, masked, sample_count, signature, task_id, model_version, graph_artifact_sha256, payload_sha256, round_id)

    def aggregate(self, messages: list[SecureMessage], round_index: int) -> dict[str, torch.Tensor]:
        if len(messages) < self.threshold:
            raise RuntimeError(f"quorum not reached: {len(messages)} < {self.threshold}")
        if len({message.party_id for message in messages}) != len(messages):
            raise ValueError("duplicate federation participant")
        for message in messages:
            if message.round_index != round_index or message.party_id not in self.party_ids:
                raise ValueError("invalid secure aggregation round")
            if message.nonce in self._seen_nonces:
                raise ValueError("replayed federation nonce")
            public_key = self._public[message.party_id]
            public_key.verify(
                bytes.fromhex(message.signature),
                self._message_bytes(
                    message.party_id,
                    message.round_index,
                    message.nonce,
                    message.payload,
                    message.sample_count,
                    task_id=message.task_id,
                    model_version=message.model_version,
                    graph_artifact_sha256=message.graph_artifact_sha256,
                    payload_sha256=message.payload_sha256,
                    round_id=message.round_id,
                ),
            )
        with self._nonce_lock:
            new_nonces = [message.nonce for message in messages]
            if self._nonce_path is not None:
                self._nonce_path.parent.mkdir(parents=True, exist_ok=True)
                with self._nonce_path.open("a", encoding="utf-8") as handle:
                    for nonce in new_nonces:
                        handle.write(nonce + "\n")
            self._seen_nonces.update(new_nonces)
        present = {message.party_id for message in messages}
        missing = [party for party in self.party_ids if party not in present]
        total_samples = sum(max(1, message.sample_count) for message in messages)
        result: dict[str, torch.Tensor] = {}
        for message in messages:
            for name, value in message.payload.items():
                corrected = value.clone()
                # Remove masks between a present and a dropped participant.
                # Pairwise masks between present participants already cancel
                # in the unweighted sum above.
                for dropped in missing:
                    delta = _mask(self._pair_seed(message.party_id, dropped, round_index, name), value.shape, value.dtype)
                    signed = delta if message.party_id < dropped else -delta
                    corrected = corrected - signed
                result[name] = result.get(name, torch.zeros_like(value)) + corrected
        return {name: value / total_samples for name, value in result.items()}


class DPAccountant:
    def __init__(self, epsilon: float = 8.0, delta: float = 1e-5, noise_multiplier: float = 4.0, clip_norm: float = 1.0):
        self.epsilon_budget = float(epsilon)
        self.delta = float(delta)
        self.noise_multiplier = float(noise_multiplier)
        self.clip_norm = float(clip_norm)
        self.steps = 0
        self.epsilon_spent = 0.0

    def privatize(self, update: Mapping[str, torch.Tensor], seed: int | None = None) -> tuple[dict[str, torch.Tensor], dict[str, float]]:
        generator = torch.Generator(device="cpu")
        if seed is not None:
            generator.manual_seed(seed)
        norm = torch.sqrt(sum(value.detach().float().square().sum() for value in update.values())).clamp_min(1e-12)
        scale = min(1.0, self.clip_norm / float(norm))
        sigma = self.noise_multiplier * (1.0 + 0.05 * self.steps)
        private = {}
        for name, value in update.items():
            clipped = value.detach().cpu() * scale
            noise = torch.randn(clipped.shape, generator=generator, dtype=clipped.dtype) * sigma * self.clip_norm
            private[name] = clipped + noise
        self.steps += 1
        self.epsilon_spent += 1.0 / max(sigma, 1e-6)
        if self.epsilon_spent > self.epsilon_budget:
            raise RuntimeError("configured DP epsilon budget exceeded")
        return private, {"epsilon_spent": self.epsilon_spent, "delta": self.delta, "clip_norm": self.clip_norm, "noise_multiplier": sigma}
