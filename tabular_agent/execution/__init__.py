# -*- coding: utf-8 -*-
"""
执行子系统：DataFrame 上的意图调度。

INTENT_GROUPS 供文档与论文描述模块划分（与代码分支对应）。
"""

from .dispatch import execute, format_result, _extract_data_insights, _build_suggest_summary

INTENT_GROUPS = {
    "basic": ["head", "columns", "shape", "sum", "mean", "count", "groupby", "describe"],
    "query_sort": ["sort", "unique", "proportion", "max_min", "pivot", "median", "yoy", "filter", "query"],
    "sales_charts": ["trend", "compare", "anomaly", "top_bottom"],
    "pro": ["pareto", "profit_margin", "mom", "correlation", "seasonal", "data_quality", "significance", "forecast", "attribution", "what_if"],
    "sql_export": ["nl_sql", "nl_sql_clean", "export_table_csv", "export_table_excel", "export_report", "suggest"],
}

SUPPORTED_INTENTS = frozenset(i for intents in INTENT_GROUPS.values() for i in intents)

INTENT_TO_DOMAIN = {intent: domain for domain, intents in INTENT_GROUPS.items() for intent in intents}

__all__ = [
    "execute",
    "format_result",
    "_extract_data_insights",
    "_build_suggest_summary",
    "INTENT_GROUPS",
    "SUPPORTED_INTENTS",
    "INTENT_TO_DOMAIN",
]
