# -*- coding: utf-8 -*-
"""
解析后预检：多表条件不足、缺少 SQL 等场景返回简短澄清文案，避免盲目执行。
"""

from __future__ import annotations

from typing import Any, List, Optional, Tuple

from .config import clarify_threshold
from .parse_meta import ParseMeta

# tasks: List[Tuple[str, dict]]


def precheck_parsed_tasks(
    tasks: List[Tuple[str, dict]],
    manager: Any,
) -> Optional[str]:
    """
    若需要用户补充信息则返回说明字符串；否则 None。
    """
    if not tasks:
        return None
    for intent, params in tasks:
        intent = (intent or "").strip().lower()
        p = params if isinstance(params, dict) else {}
        if intent == "merge":
            if not manager or not getattr(manager, "tables", None):
                return "【需要澄清】合并表需要至少加载 2 张表。当前没有多表上下文，请先上传多张表。"
            if len(manager.tables) < 2:
                return "【需要澄清】合并表需要至少 2 张表。当前仅加载了 1 张，请再添加数据表。"
        if intent == "switch_table" and manager and getattr(manager, "tables", None):
            tn = p.get("table_name")
            if tn is None or str(tn).strip() == "":
                names = list(manager.tables.keys())
                if names:
                    return "【需要澄清】请指明要切换到哪张表。已加载：" + "、".join(names)
        if intent in ("nl_sql", "nl_sql_clean"):
            sql = p.get("sql") or p.get("query")
            if not sql or not str(sql).strip():
                return "【需要澄清】请写出要执行的 SQL（只读查询用 SELECT … FROM t；清洗用 UPDATE t / DELETE FROM t WHERE …）。"
    return None


def should_trigger_uncertainty_clarification(
    parse_meta: Optional[ParseMeta],
    tasks: List[Tuple[str, dict]],
) -> bool:
    """基于置信度与缺槽位规则，判断是否应先澄清。"""
    if not tasks:
        return True
    if not parse_meta:
        return False
    if parse_meta.confidence < clarify_threshold():
        return True
    first_intent = (tasks[0][0] if tasks else "").strip().lower()
    first_params = tasks[0][1] if tasks and isinstance(tasks[0][1], dict) else {}
    for r in parse_meta.ambiguity_reasons:
        if "缺少" in r:
            if first_intent == "query" and any(first_params.get(k) for k in ("region", "product", "year", "value_min", "value_max")):
                continue
            return True
    return False


def build_uncertainty_clarification(
    query: str,
    tasks: List[Tuple[str, dict]],
    parse_meta: Optional[ParseMeta],
) -> str:
    """
    生成低置信度澄清问句。
    """
    intent = (tasks[0][0] if tasks else "").strip().lower()
    params = tasks[0][1] if tasks and isinstance(tasks[0][1], dict) else {}
    reasons = parse_meta.ambiguity_reasons if parse_meta else []
    conf = parse_meta.confidence if parse_meta else 0.0

    if intent in ("trend", "compare") and not params.get("value_column"):
        return (
            "【需要澄清】你想分析的是哪个指标？例如：销售额、利润。"
            f"\n（当前解析置信度 {conf:.2f}）"
        )
    if intent == "query" and not any(params.get(k) for k in ("region", "product", "year", "value_min", "value_max")):
        return (
            "【需要澄清】你要查询的条件还不够明确。请补充：地区 / 产品 / 年份 / 数值范围中的至少一项。"
            f"\n（当前解析置信度 {conf:.2f}）"
        )
    if intent == "merge" and (not params.get("table1") or not params.get("table2")):
        return (
            "【需要澄清】请明确要合并的两张表名。"
            f"\n（当前解析置信度 {conf:.2f}）"
        )

    reason_text = "；".join(reasons[:2]) if reasons else "问题信息不足"
    return (
        "【需要澄清】我还不能稳定判断你的意图，请补充更具体的条件。"
        f"\n- 你的原问题：{query.strip()}"
        f"\n- 不确定原因：{reason_text}"
        f"\n- 解析置信度：{conf:.2f}"
    )
