"""SHA-256 hash chain for carbon footprint audit trail."""
from __future__ import annotations

import hashlib
import json


def build_hash_chain(episodes_data: list[dict], accounting_date: str = "") -> list[str]:
    """Build an append-only SHA-256 hash chain over episode carbon metrics.

    Each link incorporates the previous hash so any tampering of earlier entries
    invalidates all subsequent links.

    Args:
        episodes_data: List of dicts with keys:
            episode_id, intensity_gen, intensity_con, intensity_mef,
            saved_con_kg, credit_grade.
        accounting_date: ISO date string included in each payload.

    Returns:
        List of hex-digest strings (one per episode), same length as input.
    """
    chain: list[str] = []
    prev_hash = "0" * 64
    for idx, ep in enumerate(episodes_data):
        payload = {
            'prev_hash': prev_hash,
            'episode_id': ep['episode_id'],
            'seq': idx,
            'intensity_gen': round(ep['intensity_gen'], 4),
            'intensity_con': round(ep['intensity_con'], 4),
            'intensity_mef': round(ep['intensity_mef'], 4),
            'saved_con_kg': round(ep['saved_con_kg'], 6),
            'credit_grade': ep.get('credit_grade', 'N/A'),
            'accounting_date': accounting_date,
        }
        current_hash = hashlib.sha256(
            json.dumps(payload, sort_keys=True).encode()
        ).hexdigest()
        chain.append(current_hash)
        prev_hash = current_hash
    return chain
