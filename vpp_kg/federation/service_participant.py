"""Participant-side gRPC client and local training worker."""

from __future__ import annotations

import hashlib
from typing import Any, Mapping

import torch

from .contracts import FederatedModelAdapter, LocalBatch
from .secure_aggregation import DPAccountant, SecureAggregator
from .service_wire import decode_tensors, dumps, encode_tensors, loads


class GrpcFederationClient:
    def __init__(self, target: str, *, channel_credentials: Any | None = None):
        try:
            import grpc
        except ImportError as exc:
            raise RuntimeError("gRPC service requires the optional service dependencies") from exc
        self.grpc = grpc
        self.channel = grpc.secure_channel(target, channel_credentials) if channel_credentials is not None else grpc.insecure_channel(target)

    def _call(self, name: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        call = self.channel.unary_unary(
            f"/kgv4.federation.FederationCoordinator/{name}",
            request_serializer=lambda value: dumps(value),
            response_deserializer=lambda value: loads(value),
        )
        result = call(dict(payload))
        if not result.get("ok"):
            raise RuntimeError(result.get("error", "federation RPC failed"))
        return result

    def register_party(self, party_id: str, *, certificate_fingerprint: str = "", signing_public_key: str = "") -> dict[str, Any]:
        return self._call("RegisterParty", {"party_id": party_id, "certificate_fingerprint": certificate_fingerprint, "signing_public_key": signing_public_key})

    def get_task_spec(self, task_id: str) -> dict[str, Any]:
        return self._call("GetTaskSpec", {"task_id": task_id})

    def get_graph_manifest(self, artifact_id: str) -> dict[str, Any]:
        return self._call("GetGraphManifest", {"artifact_id": artifact_id})

    def start_round(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        return self._call("StartRound", payload)

    def upload_masked_update(self, message: Mapping[str, Any]) -> dict[str, Any]:
        return self._call("UploadMaskedUpdate", message)

    def status(self, round_id: str) -> dict[str, Any]:
        return self._call("GetRoundStatus", {"round_id": round_id})

    def commit(self, round_id: str) -> dict[str, Any]:
        result = self._call("CommitRound", {"round_id": round_id})
        if "state" in result:
            result["state"] = decode_tensors(result["state"])
        return result

    def download_model(self, round_id: str) -> dict[str, Any]:
        result = self._call("DownloadAggregatedModel", {"round_id": round_id})
        result["state"] = decode_tensors(result["state"])
        return result

    def heartbeat(self, party_id: str) -> dict[str, Any]:
        return self._call("Heartbeat", {"party_id": party_id})


class ParticipantWorker:
    def __init__(
        self,
        *,
        party_id: str,
        party_ids: list[str],
        adapter: FederatedModelAdapter,
        client: GrpcFederationClient,
        seed: int = 20260814,
        dp_accountant: DPAccountant | None = None,
    ):
        self.party_id = party_id
        self.adapter = adapter
        self.client = client
        self.secure = SecureAggregator(party_ids, seed=seed)
        self.dp = dp_accountant or DPAccountant()

    def register(self, *, certificate_fingerprint: str = "") -> dict[str, Any]:
        return self.client.register_party(
            self.party_id,
            certificate_fingerprint=certificate_fingerprint,
            signing_public_key=self.secure.public_key_hex(self.party_id),
        )

    def upload_round(
        self,
        *,
        task_id: str,
        round_id: str,
        round_index: int,
        local_data: LocalBatch,
        local_steps: int,
    ) -> dict[str, Any]:
        self.adapter.train_local(local_data, local_steps=local_steps)
        update = self.adapter.build_update(
            task_id=task_id,
            round_id=round_id,
            participant_id=self.party_id,
            sample_count=int(local_data.x.shape[0]),
        )
        noise_seed = int.from_bytes(hashlib.sha256(f"{self.party_id}|{task_id}|{round_id}|{round_index}".encode()).digest()[:8], "big") % (2**63 - 1)
        private_payload, dp_stats = self.dp.privatize(update.payload, seed=noise_seed)
        update = type(update).create(
            task_id=update.task_id,
            round_id=update.round_id,
            participant_id=update.participant_id,
            model_version=update.model_version,
            graph_artifact_sha256=update.graph_artifact_sha256,
            sample_count=update.sample_count,
            payload=private_payload,
        )
        masked = self.secure.mask_update(
            self.party_id,
            round_index,
            update.payload,
            update.sample_count,
            task_id=update.task_id,
            round_id=update.round_id,
            model_version=update.model_version,
            graph_artifact_sha256=update.graph_artifact_sha256,
            payload_sha256=update.payload_sha256,
        )
        result = self.client.upload_masked_update({
            "party_id": masked.party_id,
            "round_index": masked.round_index,
            "round_id": masked.round_id,
            "task_id": masked.task_id,
            "model_version": masked.model_version,
            "graph_artifact_sha256": masked.graph_artifact_sha256,
            "payload_sha256": masked.payload_sha256,
            "nonce": masked.nonce,
            "sample_count": masked.sample_count,
            "signature": masked.signature,
            "payload": encode_tensors(masked.payload),
        })
        result["dp"] = dp_stats
        return result
