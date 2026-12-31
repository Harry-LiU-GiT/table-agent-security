# -*- coding: utf-8 -*-
"""
将执行器 / SQL 返回的英文技术错误转为中文提示，并给出可操作的列名线索。
"""

import re
from difflib import get_close_matches
from typing import List, Optional


def humanize_execution_message(
    message: Optional[str],
    columns: Optional[List[str]] = None,
) -> str:
    """
    对用户展示前的错误文案润色。message 为 None 时返回通用提示。
    """
    if not message or not str(message).strip():
        return "执行失败，请检查问题描述或表格列名是否与数据一致。"
    m = str(message).strip()
    cols = columns or []

    low = m.lower()
    if "no such column" in low or "不存在列" in m:
        raw = re.search(r"column[:\s]+['\"]?([^'\"]+)['\"]?", m, re.I)
        bad = raw.group(1).strip() if raw else None
        hint = ""
        if bad and cols:
            guess = get_close_matches(bad, [str(c) for c in cols], n=3, cutoff=0.4)
            if guess:
                hint = f"您是否指：{', '.join(guess)}？"
        return f"SQL 或查询中引用了不存在的列「{bad or '未知'}」。当前表可用列：{', '.join(map(str, cols[:30]))}{'…' if len(cols) > 30 else ''}。{hint}".strip()

    if "syntax error" in low or "语法错误" in m:
        return f"SQL 语法错误：{m}。请检查括号、引号与关键字是否完整。"

    if "duckdb" in low and "fail" in low:
        return f"查询执行失败（DuckDB）：{m}。可尝试改用更简单的 SELECT 或检查列名。"

    if "清洗 sql" in m or "cleaning" in low:
        return m if "必须" in m or "仅支持" in m else f"清洗 SQL 未能执行：{m}"

    if "文件不存在" in m or "filenotfound" in low:
        return m

    return m

