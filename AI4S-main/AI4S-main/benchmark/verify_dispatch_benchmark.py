#!/usr/bin/env python3
"""S2-5 20桩10节点调度压测验证（薄调用层）。

业务逻辑位于 ev_charging.recsys.serving.dispatch_benchmark_service.DispatchBenchmarkService。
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
    service = container.dispatch_benchmark()
    result = service.run()
    service.save_report(result)
    print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    return 0 if result.status == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
