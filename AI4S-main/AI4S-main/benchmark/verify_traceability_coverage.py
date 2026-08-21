#!/usr/bin/env python3
"""S1-1 碳足迹溯源完整度验证（薄调用层）。

业务逻辑位于 carbon_trust.trust.traceability_service.TraceabilityService。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from benchmark.di_container import DEFAULT_TRACE, DiContainer


def main() -> int:
    container = DiContainer()
    service = container.traceability()
    result = service.process()
    service.save_report(result)
    print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    return 0 if result.status == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
