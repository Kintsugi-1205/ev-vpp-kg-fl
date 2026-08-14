"""Coordinator gRPC facade over the transport-independent round manager."""

from __future__ import annotations

from concurrent import futures
from typing import Any, Callable, Mapping

import torch

from ..contracts import ModelSpec
from .rounds import FederationCoordinator
from .secure_aggregation import SecureMessage
from .service_wire import decode_tensors, dumps, encode_tensors, loads


class FederationCoordinatorService:
    def __init__(
        self,
        coordinator: FederationCoordinator | None = None,
        *,
        task_specs: Mapping[str, ModelSpec] | None = None,
        graph_manifests: Mapping[str, Mapping[str, Any]] | None = None,
        require_mtls: bool = True,
    ):
        self.coordinator = coordinator or FederationCoordinator()
        self.task_specs = dict(task_specs or {})
        self.graph_manifests = {key: dict(value) for key, value in (graph_manifests or {}).items()}
        self.require_mtls = require_mtls

    def _authorize(self, payload: Mapping[str, Any], context: Any) -> None:
        if not self.require_mtls:
            return
        auth_context = context.auth_context()
        if not auth_context:
            context.abort(16, "mTLS client identity is required")
        party_id = str(payload.get("party_id", ""))
        names = auth_context.get("x509_common_name", ())
        decoded_names = {value.decode("utf-8", "ignore") if isinstance(value, bytes) else str(value) for value in names}
        if party_id and decoded_names and party_id not in decoded_names:
            context.abort(16, "mTLS identity does not match party_id")

    @staticmethod
    def _ok(payload: Mapping[str, Any]) -> bytes:
        return dumps({"ok": True, **dict(payload)})

    @staticmethod
    def _error(error: Exception) -> bytes:
        return dumps({"ok": False, "error": str(error), "error_type": type(error).__name__})

    def register_party(self, payload: Mapping[str, Any], context: Any = None) -> dict[str, Any]:
        if context is not None:
            self._authorize(payload, context)
        return self.coordinator.register_party(
            str(payload["party_id"]),
            certificate_fingerprint=str(payload.get("certificate_fingerprint", "")),
            signing_public_key=str(payload.get("signing_public_key", "")),
        )

    def get_task_spec(self, payload: Mapping[str, Any], context: Any = None) -> dict[str, Any]:
        task_id = str(payload["task_id"])
        spec = self.task_specs.get(task_id)
        if spec is None:
            raise KeyError(f"unknown task: {task_id}")
        return spec.to_dict()

    def get_graph_manifest(self, payload: Mapping[str, Any], context: Any = None) -> dict[str, Any]:
        artifact_id = str(payload["artifact_id"])
        if artifact_id not in self.graph_manifests:
            raise KeyError(f"unknown graph artifact: {artifact_id}")
        return dict(self.graph_manifests[artifact_id])

    def start_round(self, payload: Mapping[str, Any], context: Any = None) -> dict[str, Any]:
        spec = ModelSpec(**dict(payload["model_spec"]))
        round_state = self.coordinator.start_round(
            task_id=str(payload["task_id"]),
            round_id=str(payload["round_id"]),
            round_index=int(payload["round_index"]),
            spec=spec,
            party_ids=[str(value) for value in payload["party_ids"]],
            base_state=decode_tensors(payload["base_state"]),
        )
        return round_state.status()

    def upload_masked_update(self, payload: Mapping[str, Any], context: Any = None) -> dict[str, Any]:
        message = SecureMessage(
            party_id=str(payload["party_id"]),
            round_index=int(payload["round_index"]),
            nonce=str(payload["nonce"]),
            payload=decode_tensors(payload["payload"]),
            sample_count=int(payload["sample_count"]),
            signature=str(payload["signature"]),
            task_id=str(payload.get("task_id", "")),
            model_version=str(payload.get("model_version", "")),
            graph_artifact_sha256=str(payload.get("graph_artifact_sha256", "")),
            payload_sha256=str(payload.get("payload_sha256", "")),
            round_id=str(payload.get("round_id", "")),
        )
        self._authorize(payload, context) if context is not None else None
        return self.coordinator.upload(message)

    def get_round_status(self, payload: Mapping[str, Any], context: Any = None) -> dict[str, Any]:
        return self.coordinator.status(str(payload["round_id"]))

    def commit_round(self, payload: Mapping[str, Any], context: Any = None) -> dict[str, Any]:
        result = self.coordinator.commit(str(payload["round_id"]))
        result["state"] = encode_tensors(result["state"])
        return result

    def download_aggregated_model(self, payload: Mapping[str, Any], context: Any = None) -> dict[str, Any]:
        round_state = self.coordinator.rounds[str(payload["round_id"])]
        if round_state.state != "committed" or round_state.aggregated_state is None:
            raise RuntimeError("aggregated model is not available")
        return {"round_id": round_state.round_id, "model_version": round_state.spec.model_version, "state": encode_tensors(round_state.aggregated_state)}

    def heartbeat(self, payload: Mapping[str, Any], context: Any = None) -> dict[str, Any]:
        return {"party_id": str(payload.get("party_id", "")), "status": "ok"}

    def generic_handler(self):
        try:
            import grpc
        except ImportError as exc:
            raise RuntimeError("gRPC service requires the optional service dependencies") from exc

        methods: dict[str, Callable[[Mapping[str, Any], Any], dict[str, Any]]] = {
            "RegisterParty": self.register_party,
            "GetTaskSpec": self.get_task_spec,
            "GetGraphManifest": self.get_graph_manifest,
            "StartRound": self.start_round,
            "UploadMaskedUpdate": self.upload_masked_update,
            "GetRoundStatus": self.get_round_status,
            "CommitRound": self.commit_round,
            "DownloadAggregatedModel": self.download_aggregated_model,
            "Heartbeat": self.heartbeat,
        }

        def invoke(function: Callable[[Mapping[str, Any], Any], dict[str, Any]], raw: bytes, context: Any) -> bytes:
            try:
                return self._ok(function(loads(raw), context))
            except Exception as exc:
                return self._error(exc)

        handlers = {
            name: grpc.unary_unary_rpc_method_handler(
                lambda raw, context, function=function: invoke(function, raw, context),
                request_deserializer=lambda value: value,
                response_serializer=lambda value: value,
            )
            for name, function in methods.items()
        }
        return grpc.method_handlers_generic_handler("kgv4.federation.FederationCoordinator", handlers)


def serve_coordinator(
    host: str,
    port: int,
    service: FederationCoordinatorService,
    *,
    server_credentials: Any | None = None,
    max_workers: int = 8,
):
    try:
        import grpc
    except ImportError as exc:
        raise RuntimeError("gRPC service requires the optional service dependencies") from exc
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=max_workers))
    server.add_generic_rpc_handlers((service.generic_handler(),))
    address = f"{host}:{port}"
    if server_credentials is None:
        server.add_insecure_port(address)
    else:
        server.add_secure_port(address, server_credentials)
    server.start()
    return server
