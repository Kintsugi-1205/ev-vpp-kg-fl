"""Benchmark 脚本测试密钥注入（C7 抽取自 verify_zk_soundness.py 等）。

背景：S1 硬化后 ``signed_assertion`` 缺省 ``LCA_SIGNING_KEY`` 即抛
``RuntimeError``；``benchmark/verify_*.py`` 独立运行不经 pytest conftest，
需各自 ``setdefault``。原本 3 处脚本各自维护 → 抽取到本模块统一注入。

用法（在 verify_*.py 顶部）：

    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from _bootstrap import *  # noqa: F401,F403  注入测试密钥

约定：
- 测试密钥 ``test-only-`` + ``0`` * 32（与 ``tests/conftest.py`` 同源）；
- 已设则尊重外部值（CI 注入生产密钥时不被覆盖）；
- 不导入任何业务模块，仅做 ``os.environ.setdefault``。
"""
from __future__ import annotations

import os

# 与 tests/conftest.py 同源；benchmark 与 pytest 共用同一确定性测试密钥
os.environ.setdefault("LCA_SIGNING_KEY", "test-only-" + "0" * 32)

__all__: list[str] = []  # 仅副作用，不导出符号
