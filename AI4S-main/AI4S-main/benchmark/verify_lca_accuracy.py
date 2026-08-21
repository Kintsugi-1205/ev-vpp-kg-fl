#!/usr/bin/env python3
"""S1-2 碳效计算准确率验证（薄调用层）。

业务逻辑位于 carbon_trust.engine.lca_accuracy_service.LcaAccuracyService。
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
    service = container.lca_accuracy()
    result = service.evaluate()
    print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    return 0 if result.status == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
