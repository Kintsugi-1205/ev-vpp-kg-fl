"""EV-VPP knowledge graph v2.

The v2 package is the only runtime knowledge-graph implementation.  It uses
explicit node/edge tables, train-only preprocessing state, and models trained
from the repository's raw EV traces.
"""

from ev_vpp.kg.schema import KG_SCHEMA_VERSION, EdgeRecord, NodeRecord
from ev_vpp.kg.vehicle_knowledge import VehicleKnowledgeGraph, load_vehicle_knowledge

__all__ = [
    "KG_SCHEMA_VERSION", "EdgeRecord", "NodeRecord",
    "VehicleKnowledgeGraph", "load_vehicle_knowledge",
]
