# -*- coding: utf-8 -*-
"""执行层：基础意图处理器。"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import pandas as pd


def _first_numeric(df: pd.DataFrame) -> Optional[str]:
    for c in df.columns:
        if pd.api.types.is_numeric_dtype(df[c]):
            return c
    return None


def execute_basic_intent(
    df: pd.DataFrame,
    intent: str,
    params: Dict[str, Any],
    format_num,
) -> Optional[Tuple[str, Any, Optional[Path]]]:
    """
    基础查询域：无复杂分析依赖、纯 DataFrame 级统计。
    返回 None 表示不由该域处理。
    """
    if intent == "head":
        n = params.get("n", 10)
        sub = df.head(int(n))
        return f"前 {min(int(n), len(sub))} 行：", sub, None

    if intent == "columns":
        return "列名：", list(df.columns), None

    if intent == "shape":
        r, c = df.shape
        if params.get("emphasize_rows"):
            return f"共有 {r} 条数据（{r} 行 × {c} 列）。", None, None
        return f"表格共有 {r} 行、{c} 列。", None, None

    if intent == "sum":
        col = params.get("column") or params.get("value_column")
        if col is None or col not in df.columns:
            return "请指定要求和的列名。", None, None
        val = float(df[col].sum())
        val_str = format_num(val)
        return f"列「{col}」的总和为：{val_str}", None, None

    if intent == "mean":
        col = params.get("column") or params.get("value_column")
        if col is None or col not in df.columns:
            return "请指定要求平均的列名。", None, None
        val = float(df[col].mean())
        val_str = format_num(val) if abs(val) >= 100000 else f"{val:,.2f}"
        return f"列「{col}」的平均值为：{val_str}", None, None

    if intent == "count":
        col = params.get("column")
        if col is None or col not in df.columns:
            return "总行数：", len(df), None
        return f"列「{col}」非空计数：", int(df[col].count()), None

    if intent == "groupby":
        col = params.get("column") or params.get("group_column")
        agg_col = params.get("agg_column") or params.get("value_column")
        agg = params.get("agg", "sum")
        if col is None or col not in df.columns:
            return "请指定分组列名。", None, None
        g = df.groupby(col, dropna=False)
        if agg == "count" or agg == "数量":
            res = g.size().reset_index(name="数量")
        elif agg == "mean" and agg_col and agg_col in df.columns:
            res = g[agg_col].mean().reset_index()
        else:
            agg_col = agg_col or _first_numeric(df)
            if agg_col and agg_col in df.columns:
                res = g[agg_col].sum().reset_index()
            else:
                res = g.size().reset_index(name="数量")
        return f"按「{col}」分组统计：", res, None

    if intent == "describe":
        from ..config import describe_max_rows

        cap = describe_max_rows()
        n = len(df)
        if n > cap:
            dsub = df.sample(n=cap, random_state=0)
            desc = dsub.describe(include="all")
            title = f"数值/分类描述统计（基于随机 {cap} 行样本，全表 {n} 行）："
        else:
            desc = df.describe(include="all")
            title = "数值/分类描述统计："
        return title, desc, None

    return None

