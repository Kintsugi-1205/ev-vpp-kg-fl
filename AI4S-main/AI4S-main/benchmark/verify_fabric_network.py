#!/usr/bin/env python3
"""S1-3 Fabric测试网络验证（薄调用层）。

业务逻辑位于 carbon_trust.trust.ledger.fabric_testnet_service.FabricTestNetworkService。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from benchmark.di_container import DiContainer


def main() -> int:
    container = DiContainer()
    service = container.fabric_network()
    result = service.run()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
