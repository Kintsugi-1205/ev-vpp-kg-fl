"""UK碳排放建模数据加载模块

提供统一的数据加载接口，支持：
- UK统一数据集（NASA气象 + NESO燃料组成 + 碳强度）
- GridCharge历史碳强度缓存数据
- 时间序列训练/测试集切分
"""

import pandas as pd
import numpy as np
from pathlib import Path
from typing import Tuple, Optional

try:
    import yaml
except ImportError:
    yaml = None  # type: ignore


def load_config(config_path: str = "config/params.yaml") -> dict:
    """加载配置文件
    
    Args:
        config_path: YAML配置文件路径
        
    Returns:
        解析后的配置字典
        
    Raises:
        FileNotFoundError: 配置文件不存在
    """
    if yaml is None:
        raise ImportError("需要安装pyyaml: pip install pyyaml")
    path = Path(config_path)
    if not path.exists():
        raise FileNotFoundError(f"配置文件不存在: {config_path}")
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_uk_unified(path: str) -> pd.DataFrame:
    """
    加载UK统一数据集（NASA气象 + NESO燃料组成 + 碳强度）
    
    Args:
        path: CSV文件路径
        
    Returns:
        DataFrame with DatetimeIndex (UTC), validated columns
        
    Raises:
        FileNotFoundError: 文件不存在
        ValueError: 如果缺少必要列
    """
    REQUIRED_COLS = [
        "timestamp", "ci_actual",
        "WS10M", "WS50M", "T2M", "ALLSKY_SFC_SW_DWN",
        "CLRSKY_SFC_SW_DWN", "CLOUD_AMT", "RH2M", "PS", "WD10M",
    ]

    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"数据文件不存在: {path}")

    df = pd.read_csv(file_path)

    # 检查必要列
    missing = [c for c in REQUIRED_COLS if c not in df.columns]
    if missing:
        raise ValueError(f"缺少必要列: {missing}")

    # 解析时间戳并设为索引
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df = df.set_index("timestamp").sort_index()

    # 处理缺失值：数值列先前向填充，再线性插值兜底
    numeric_cols = df.select_dtypes(include=[np.number]).columns
    df[numeric_cols] = df[numeric_cols].ffill().interpolate(method="linear")

    return df


def load_gridcharge_carbon(path: str) -> pd.DataFrame:
    """
    加载GridCharge历史碳强度缓存数据
    
    Args:
        path: CSV路径
        
    Returns:
        DataFrame with DatetimeIndex (UTC), carbon_intensity column
        
    Raises:
        FileNotFoundError: 文件不存在
        ValueError: 缺少carbon_intensity列
    """
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"数据文件不存在: {path}")

    df = pd.read_csv(file_path)

    if "timestamp" not in df.columns:
        raise ValueError("缺少必要列: timestamp")

    # 兼容不同列名：intensity_actual / carbon_intensity / intensity
    ci_col = None
    for col_name in ["carbon_intensity", "intensity_actual", "intensity"]:
        if col_name in df.columns:
            ci_col = col_name
            break
    if ci_col is None:
        raise ValueError(
            "缺少碳强度列（需要carbon_intensity/intensity_actual/intensity之一）"
        )

    # 统一重命名为 carbon_intensity
    if ci_col != "carbon_intensity":
        df = df.rename(columns={ci_col: "carbon_intensity"})

    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df = df.set_index("timestamp").sort_index()

    # 去除重复时间戳，保留首次出现
    df = df[~df.index.duplicated(keep="first")]

    # 前向填充缺失
    df["carbon_intensity"] = df["carbon_intensity"].ffill()

    return df


def split_train_test(
    df: pd.DataFrame,
    target_date: str,
    train_days: int = 90,
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """
    按时间序列切分训练集和测试集
    
    Args:
        df: 完整数据集（需有DatetimeIndex）
        target_date: 目标预测日期 (e.g. "2022-12-15")
        train_days: 训练窗口天数 (默认90天)
        
    Returns:
        (train_df, test_df)
        - train_df: target_date前train_days天的数据
        - test_df: target_date当天的48个半小时数据
        
    Raises:
        ValueError: 训练集或测试集为空
    """
    target = pd.Timestamp(target_date, tz="UTC")
    train_start = target - pd.Timedelta(days=train_days)
    test_end = target + pd.Timedelta(days=1)

    train_df = df[(df.index >= train_start) & (df.index < target)]
    test_df = df[(df.index >= target) & (df.index < test_end)]

    if train_df.empty:
        raise ValueError(
            f"训练集为空: {train_start.date()} ~ {target.date()} 范围无数据"
        )
    if test_df.empty:
        raise ValueError(f"测试集为空: {target.date()} 当天无数据")

    return train_df, test_df


if __name__ == "__main__":
    # 简单测试示例
    print("=== UK数据加载模块测试 ===\n")

    # 1. 加载统一数据集
    unified_path = "data/uk_aligned/uk_unified_edinburgh_2022-01-01_2024-12-31.csv"
    try:
        df = load_uk_unified(unified_path)
        print(f"[统一数据集] 形状: {df.shape}")
        print(f"  时间范围: {df.index.min()} ~ {df.index.max()}")
        print(f"  列: {list(df.columns[:10])}...\n")
    except (FileNotFoundError, ValueError) as e:
        print(f"[统一数据集] 加载失败: {e}\n")

    # 2. 加载GridCharge碳强度
    gc_path = "data/gridcharge/historical_carbon/uk_carbon_2022_2025.csv"
    try:
        gc_df = load_gridcharge_carbon(gc_path)
        print(f"[GridCharge] 形状: {gc_df.shape}")
        print(f"  时间范围: {gc_df.index.min()} ~ {gc_df.index.max()}\n")
    except (FileNotFoundError, ValueError) as e:
        print(f"[GridCharge] 加载失败: {e}\n")

    # 3. 切分训练/测试集
    try:
        train_df, test_df = split_train_test(df, "2022-12-15", train_days=90)
        print(f"[切分] 训练集: {train_df.shape}, 测试集: {test_df.shape}")
        print(f"  训练范围: {train_df.index.min().date()} ~ {train_df.index.max().date()}")
        print(f"  测试范围: {test_df.index.min().date()} ~ {test_df.index.max().date()}")
    except (ValueError, NameError) as e:
        print(f"[切分] 失败: {e}")
