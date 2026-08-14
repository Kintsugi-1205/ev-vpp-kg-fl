"""EV-VPP knowledge graph, ST-GNN, adapter, and ADP-VFL runtime."""

from .config import RuntimeConfig
from .models.fusion import KGv4Model

__all__ = ["KGv4Model", "RuntimeConfig"]
__version__ = "4.0.0"
