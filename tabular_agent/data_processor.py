# -*- coding: utf-8 -*-
"""
数据处理模块：销售数据读取、类型识别、清洗与格式化。
对应开题任务书：实现表格数据的智能读取与解析。
"""

import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

import pandas as pd

from .config import quality_sample_rows


# 常见销售字段的中英文映射
SALES_FIELD_ALIASES = {
    "日期": ["日期", "时间", "date", "time", "月份", "年月"],
    "地区": ["地区", "区域", "region", "城市", "省份", "国家", "country"],
    "产品类别": ["产品", "产品类别", "类别", "product", "category"],
    "销售额": ["销售额", "销售", "收入", "sales", "revenue"],
    "利润": ["利润", "profit", "毛利"],
}


def _infer_column_role(col_name: str, sample: pd.Series) -> str:
    """根据列名和样本数据推断列的角色类型。"""
    name_lower = str(col_name).lower().strip()
    for role, aliases in SALES_FIELD_ALIASES.items():
        for a in aliases:
            if a in col_name or a in name_lower:
                return role

    # 基于样本推断
    if pd.api.types.is_datetime64_any_dtype(sample) or _looks_like_date(sample):
        return "日期"
    if pd.api.types.is_numeric_dtype(sample):
        if "利润" in str(col_name) or "profit" in name_lower:
            return "利润"
        if "销售" in str(col_name) or "sales" in name_lower or "收入" in str(col_name):
            return "销售额"
        return "数值"
    if sample.nunique() < 20 and sample.dtype == "object":
        if "地区" in str(col_name) or "区域" in str(col_name) or "城市" in str(col_name):
            return "地区"
        if "产品" in str(col_name) or "类别" in str(col_name):
            return "产品类别"
    return "文本"


def _looks_like_date(s: pd.Series) -> bool:
    """简单判断是否像日期列。排除纯数字列（如销售额、利润）。"""
    if pd.api.types.is_numeric_dtype(s):
        return False
    try:
        sample = s.dropna().head(5)
        if len(sample) == 0:
            return False
        # 必须像日期字符串（含 - 或 /）
        sample_str = sample.astype(str)
        if not any(("-" in v or "/" in v) for v in sample_str):
            return False
        pd.to_datetime(sample)
        return True
    except Exception:
        return False


def load_and_preprocess(
    path: Union[str, Path],
    *,
    nrows: Optional[int] = None,
    usecols: Optional[List[Union[str, int]]] = None,
) -> pd.DataFrame:
    """
    加载并预处理销售数据表。
    - 支持 CSV、Excel
    - nrows / usecols：大表时可只读前若干行或指定列（CSV 原生支持；Excel 仅 nrows）
    - 清洗空值
    - 格式化日期字段
    - 自动识别列类型
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"文件不存在: {path}")

    suffix = path.suffix.lower()
    if suffix == ".csv":
        df = pd.read_csv(path, nrows=nrows, usecols=usecols)
    elif suffix in (".xlsx", ".xls"):
        kw = {}
        if nrows is not None:
            kw["nrows"] = nrows
        df = pd.read_excel(path, **kw)
        if usecols is not None:
            cols = [c for c in usecols if c in df.columns]
            if cols:
                df = df[cols]
    else:
        raise ValueError(f"不支持的文件格式: {suffix}")

    # 清洗：删除全空行
    df = df.dropna(how="all")
    # 仅对名称像日期的列尝试解析
    date_like_names = ["日期", "时间", "date", "time", "年月", "月份"]
    for col in df.columns:
        if any(d in str(col) for d in date_like_names) and _looks_like_date(df[col]):
            try:
                df[col] = pd.to_datetime(df[col], errors="coerce")
            except Exception:
                pass
    return df


def detect_column_types(df: pd.DataFrame) -> Dict[str, str]:
    """
    检测每列的角色类型（日期、地区、产品类别、销售额、利润等）。
    用于后续分析时自动选择合适列。
    """
    result = {}
    for col in df.columns:
        result[col] = _infer_column_role(col, df[col])
    return result


def get_enhanced_schema(df: pd.DataFrame, sample_rows: int = 5) -> Dict[str, Any]:
    """
    增强的 schema：包含列类型、角色、样本，便于 LLM 理解。
    """
    dtypes = df.dtypes.astype(str).to_dict()
    columns = list(df.columns)
    col_roles = detect_column_types(df)

    type_map = {
        "object": "文本",
        "int64": "整数",
        "float64": "小数",
        "bool": "布尔",
        "datetime64[ns]": "日期",
    }
    col_types = {
        c: type_map.get(str(dtypes.get(c, "object")), "文本")
        for c in columns
    }

    sample = df.head(sample_rows).to_dict(orient="records") if len(df) > 0 else []

    return {
        "columns": columns,
        "column_types": col_types,
        "column_roles": col_roles,
        "row_count": len(df),
        "sample": sample,
        "dtypes_raw": dtypes,
    }


def schema_for_llm(schema: Dict[str, Any]) -> str:
    """生成给 LLM 的 schema 描述文本。"""
    parts = [
        f"表格共 {schema['row_count']} 行，列如下：",
    ]
    for col in schema["columns"]:
        t = schema["column_types"].get(col, "文本")
        r = schema.get("column_roles", {}).get(col, "")
        role_str = f"（{r}）" if r else ""
        parts.append(f"  - {col}: {t}{role_str}")
    return "\n".join(parts)


def data_quality_report(df: pd.DataFrame, heavy_sample_rows: Optional[int] = None) -> Dict[str, Any]:
    """
    数据质量报告：缺失值、重复值、异常值概览。
    行数超过 TABULAR_QUALITY_SAMPLE_ROWS（默认 150000）时，对缺失/重复在随机样本上统计并在报告中注明。
    """
    cap = heavy_sample_rows or quality_sample_rows()
    n = len(df)
    report: Dict[str, Any] = {
        "总行数": n,
        "总列数": len(df.columns),
        "缺失值": {},
        "列类型": df.dtypes.astype(str).to_dict(),
    }
    if n == 0:
        report["重复行数"] = 0
        return report

    if n > cap:
        w = df.sample(n=cap, random_state=0)
        report["质量报告_采样说明"] = (
            f"缺失与重复统计基于随机 {cap} 行样本（全表共 {n} 行），列类型为全表推断。"
        )
        report["重复行数"] = int(w.duplicated().sum())
        denom = cap
        iter_df = w
    else:
        report["重复行数"] = int(df.duplicated().sum())
        denom = n
        iter_df = df

    for col in iter_df.columns:
        missing = iter_df[col].isna().sum()
        if missing > 0:
            report["缺失值"][col] = {"数量": int(missing), "占比(%)": round(missing / denom * 100, 2)}
    return report
