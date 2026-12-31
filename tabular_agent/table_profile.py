# -*- coding: utf-8 -*-
"""
表格语义画像：由 schema + DataFrame 统一解析日期/地区/产品/度量列，供规则解析与分析模块共用。
换领域时可扩展角色映射，减少在 analyzer 内硬编码列名。
"""

from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import pandas as pd


def get_date_col(df: pd.DataFrame, schema: Dict) -> Optional[str]:
    roles = schema.get("column_roles", {})
    for col, role in roles.items():
        if role == "日期" and col in df.columns:
            return col
    for col in df.columns:
        if pd.api.types.is_datetime64_any_dtype(df[col]):
            return col
    return None


def get_region_col(df: pd.DataFrame, schema: Dict) -> Optional[str]:
    roles = schema.get("column_roles", {})
    for col, role in roles.items():
        if role == "地区" and col in df.columns:
            return col
    for name in ["地区", "区域", "城市"]:
        if name in df.columns:
            return name
    return None


def get_product_col(df: pd.DataFrame, schema: Dict) -> Optional[str]:
    roles = schema.get("column_roles", {})
    for col, role in roles.items():
        if role == "产品类别" and col in df.columns:
            return col
    for name in ["产品类别", "产品", "类别"]:
        if name in df.columns:
            return name
    return None


def get_value_col(df: pd.DataFrame, schema: Dict, prefer: str = "销售额") -> Optional[str]:
    roles = schema.get("column_roles", {})
    for col, role in roles.items():
        if role == prefer and col in df.columns and pd.api.types.is_numeric_dtype(df[col]):
            return col
    for name in ["销售额", "利润", "销售", "收入"]:
        if name in df.columns and pd.api.types.is_numeric_dtype(df[name]):
            return name
    for col in df.columns:
        if pd.api.types.is_numeric_dtype(df[col]):
            return col
    return None


@dataclass
class TableProfile:
    """当前表的列角色视图（轻量，不拷贝 DataFrame）。"""

    df: Optional[pd.DataFrame]
    schema: Dict[str, Any]

    @classmethod
    def from_context(cls, df: Optional[pd.DataFrame], schema: Dict[str, Any]) -> "TableProfile":
        return cls(df=df, schema=schema or {})

    def col_by_role(self, role: str) -> Optional[str]:
        for c, r in self.schema.get("column_roles", {}).items():
            if r == role and (self.df is None or c in self.df.columns):
                return c
        return None

    @property
    def columns(self) -> List[str]:
        return list(self.schema.get("columns") or [])

    def date_col(self) -> Optional[str]:
        if self.df is None or self.df.empty:
            return None
        return get_date_col(self.df, self.schema)

    def region_col(self) -> Optional[str]:
        if self.df is None or self.df.empty:
            return None
        return get_region_col(self.df, self.schema)

    def product_col(self) -> Optional[str]:
        if self.df is None or self.df.empty:
            return None
        return get_product_col(self.df, self.schema)

    def default_revenue_col(self) -> Optional[str]:
        if self.df is None or self.df.empty:
            return None
        return get_value_col(self.df, self.schema, "销售额")

    def default_profit_col(self) -> Optional[str]:
        if self.df is None or self.df.empty:
            return None
        return get_value_col(self.df, self.schema, "利润")
