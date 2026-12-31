# -*- coding: utf-8 -*-
"""表格 schema：列名、类型、样本，用于给智能体/LLM 理解表结构."""

from typing import Any, Dict
import pandas as pd


def get_schema(df: pd.DataFrame, sample_rows: int = 3) -> Dict[str, Any]:
    """
    获取表格的 schema 描述，便于自然语言理解。
    :param df: 表格
    :param sample_rows: 用于预览的行数
    """
    dtypes = df.dtypes.astype(str).to_dict()
    columns = list(df.columns)
    type_map = {
        "object": "文本",
        "int64": "整数",
        "float64": "小数",
        "bool": "布尔",
        "datetime64[ns]": "日期时间",
    }
    col_types = [
        type_map.get(str(dtypes.get(c, "object")), "文本")
        for c in columns
    ]
    sample = df.head(sample_rows) if len(df) > 0 else df

    return {
        "columns": columns,
        "column_types": dict(zip(columns, col_types)),
        "row_count": len(df),
        "sample": sample.to_dict(orient="records"),
        "dtypes_raw": dtypes,
    }


def schema_summary(schema: Dict[str, Any]) -> str:
    """生成给人/LLM 看的简短 schema 摘要."""
    parts = [
        f"共 {schema['row_count']} 行。",
        "列：",
    ]
    for col in schema["columns"]:
        t = schema["column_types"].get(col, "文本")
        parts.append(f"  - {col} ({t})")
    return "\n".join(parts)
