# -*- coding: utf-8 -*-
"""
解析器允许的意图全集：执行器意图（SUPPORTED_INTENTS）+ 仅在 Agent 内处理的意图。
供 LLM 提示词校验与规则解析共用，避免 intent 清单漂移。
"""

from __future__ import annotations

from typing import Dict, List, Optional

from .execution import SUPPORTED_INTENTS

# 不进入 execution.dispatch.execute，由 TabularAgent.ask 直接处理
EXTRA_AGENT_ONLY_INTENTS = frozenset(
    {
        "merge",
        "list_tables",
        "tables_overview",
        "switch_table",
        "trend_extremum",
    }
)

ALL_PARSER_INTENTS: frozenset[str] = frozenset(SUPPORTED_INTENTS) | EXTRA_AGENT_ONLY_INTENTS

INTENTS_SORTED_FOR_PROMPT: str = ", ".join(sorted(ALL_PARSER_INTENTS))

# 多表示例/论文数据：用户口语「销售表」「产品」→ 实际 manager 表名
MERGE_TABLE_ALIASES: Dict[str, str] = {
    "销售表": "sales_multi",
    "销售": "sales_multi",
    "订单": "sales_multi",
    "产品表": "products",
    "产品": "products",
    "交易表": "online_retail_transactions",
    "交易": "online_retail_transactions",
    "明细表": "online_retail_transactions",
    "商品表": "online_retail_products",
    "商品": "online_retail_products",
    "客户表": "online_retail_customers",
    "客户": "online_retail_customers",
    "原始交易表": "online_retail_raw_transactions",
    "原始商品表": "online_retail_raw_products",
    "原始客户表": "online_retail_raw_customers",
    "交易原始表": "online_retail_raw_transactions",
    "商品原始表": "online_retail_raw_products",
    "客户原始表": "online_retail_raw_customers",
}


def is_allowed_intent(intent: str) -> bool:
    return intent.strip().lower() in ALL_PARSER_INTENTS


def normalize_intent(intent: str) -> str:
    return (intent or "").strip().lower()


def apply_merge_alias(name: Optional[str], available: List[str]) -> Optional[str]:
    """将用户口中的表名/别名解析为 manager 中存在的真实表名。"""
    if not name or not available:
        return name
    s = str(name).strip()
    if s in available:
        return s
    real = MERGE_TABLE_ALIASES.get(s)
    if real and real in available:
        return real
    for alias, r in sorted(MERGE_TABLE_ALIASES.items(), key=lambda x: -len(x[0])):
        if alias in s and r in available:
            return r
    return s


def resolve_merge_pair(
    t1: Optional[str],
    t2: Optional[str],
    available: List[str],
) -> tuple[Optional[str], Optional[str]]:
    """对 merge 的 table1/table2 应用别名映射。"""
    a1 = apply_merge_alias(t1, available)
    a2 = apply_merge_alias(t2, available)
    for alias, real in sorted(MERGE_TABLE_ALIASES.items(), key=lambda x: -len(x[0])):
        if real not in available:
            continue
        if t1 and (alias in str(t1) or t1 == alias):
            a1 = real
        if t2 and (alias in str(t2) or t2 == alias):
            a2 = real
    return a1, a2
