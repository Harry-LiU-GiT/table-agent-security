# -*- coding: utf-8 -*-
"""表格加载：支持 CSV、Excel."""

from pathlib import Path
from typing import Union

import pandas as pd


def load_table(path: Union[str, Path]) -> pd.DataFrame:
    """
    根据扩展名加载 CSV 或 Excel 表格。
    :param path: 文件路径
    :return: DataFrame
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"文件不存在: {path}")

    suffix = path.suffix.lower()
    if suffix == ".csv":
        return pd.read_csv(path)
    if suffix in (".xlsx", ".xls"):
        return pd.read_excel(path)
    raise ValueError(f"不支持的文件格式: {suffix}，仅支持 .csv / .xlsx / .xls")


def infer_path(path: Union[str, Path]) -> Path:
    """若为相对路径，则相对于当前工作目录解析."""
    return Path(path).resolve()
