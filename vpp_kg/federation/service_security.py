"""mTLS credential helpers and key-provider contracts."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


class KeyProvider(Protocol):
    def signing_key(self, party_id: str) -> bytes: ...

    def certificate(self, party_id: str) -> bytes: ...


@dataclass(frozen=True)
class FileKeyProvider:
    root: Path

    def signing_key(self, party_id: str) -> bytes:
        return (self.root / f"{party_id}.key").read_bytes()

    def certificate(self, party_id: str) -> bytes:
        return (self.root / f"{party_id}.crt").read_bytes()


def server_credentials(cert_chain: bytes, private_key: bytes, client_ca: bytes):
    try:
        import grpc
    except ImportError as exc:
        raise RuntimeError("gRPC service requires the optional service dependencies") from exc
    return grpc.ssl_server_credentials(((private_key, cert_chain),), root_certificates=client_ca, require_client_auth=True)


def client_credentials(cert_chain: bytes, private_key: bytes, server_ca: bytes):
    try:
        import grpc
    except ImportError as exc:
        raise RuntimeError("gRPC service requires the optional service dependencies") from exc
    return grpc.ssl_channel_credentials(root_certificates=server_ca, private_key=private_key, certificate_chain=cert_chain)
