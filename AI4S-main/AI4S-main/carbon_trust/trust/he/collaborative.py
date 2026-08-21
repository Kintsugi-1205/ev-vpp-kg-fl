"""Cross-domain private aggregation built on Paillier HE.

Aggregates party-local metrics without exposing raw values to the aggregator.
The public key can be shared across domains; only the trusted decryptor holds
the private key used to recover encrypted sums.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from carbon_trust.trust.he.paillier import PaillierKeyPair, generate_keypair


@dataclass(frozen=True)
class EncryptedMetric:
    party: str
    metric: str
    ciphertext: int
    scale: int


class HomomorphicAggregationEngine:
    def __init__(self, keypair: PaillierKeyPair | None = None, scale: int = 1000):
        self._keypair = keypair or generate_keypair()
        self._scale = scale

    @property
    def public_key(self):
        return self._keypair.public_key

    @property
    def scale(self) -> int:
        return self._scale

    def encrypt_value(self, party: str, metric: str, value: float) -> EncryptedMetric:
        encoded = encode_float(value, self._scale)
        ciphertext = self.public_key.encrypt(encoded)
        return EncryptedMetric(party=party, metric=metric, ciphertext=ciphertext, scale=self._scale)

    def aggregate(self, encrypted_metrics: Iterable[EncryptedMetric]) -> dict[str, float]:
        by_metric: dict[str, list[int]] = {}
        for item in encrypted_metrics:
            by_metric.setdefault(item.metric, []).append(item.ciphertext)
        out: dict[str, float] = {}
        for metric, ciphertexts in by_metric.items():
            total_cipher = self.public_key.add(*ciphertexts)
            decoded = decode_float(self._keypair.private_key.decrypt(total_cipher), self._scale)
            out[metric] = decoded
        return out

    def aggregate_named_metrics(self, parties: dict[str, dict[str, float]]) -> dict:
        encrypted: list[EncryptedMetric] = []
        for party, metrics in sorted(parties.items()):
            for metric, value in sorted(metrics.items()):
                encrypted.append(self.encrypt_value(party, metric, float(value)))
        totals = self.aggregate(encrypted)
        return {
            "scheme": "paillier",
            "scale": self._scale,
            "party_count": len(parties),
            "metric_count": len(totals),
            "totals": {k: round(v, 6) for k, v in sorted(totals.items())},
            "ciphertexts": [
                {
                    "party": item.party,
                    "metric": item.metric,
                    "ciphertext_hex": format(item.ciphertext, "x"),
                }
                for item in encrypted
            ],
        }


def encode_float(value: float, scale: int = 1000) -> int:
    if value < 0:
        raise ValueError("negative values are not supported in this aggregation path")
    return int(round(float(value) * scale))


def decode_float(value: int, scale: int = 1000) -> float:
    return float(value) / float(scale)
