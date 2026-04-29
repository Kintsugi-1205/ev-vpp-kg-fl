"""
项目路径工具。

所有数据文件统一从 data/ 目录读取，避免脚本在不同工作目录运行时找不到数据。
"""

from __future__ import annotations

from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent
DATA_DIR = PROJECT_ROOT / "data"
OUTPUT_DIR = PROJECT_ROOT / "output_viz"


def data_path(filename: str) -> str:
    """返回 data/ 下文件的绝对路径字符串。

    为兼容旧脚本，若 data/<filename> 不存在但 data/raw/<filename>
    存在，则返回 raw 数据路径。
    """
    path = DATA_DIR / filename
    if path.exists():
        return str(path)

    raw_path = DATA_DIR / "raw" / filename
    if raw_path.exists():
        return str(raw_path)

    return str(path)


def output_path(filename: str) -> str:
    """返回 output_viz/ 下文件的绝对路径字符串。"""
    OUTPUT_DIR.mkdir(exist_ok=True)
    return str(OUTPUT_DIR / filename)
