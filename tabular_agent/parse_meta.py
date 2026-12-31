# -*- coding: utf-8 -*-
"""
解析元信息：为规则/LLM 解析输出统一的置信度与歧义原因。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Sequence, Tuple


Task = Tuple[str, Dict[str, Any]]


@dataclass
class ParseMeta:
    """一次解析的元数据，用于澄清触发与实验统计。"""

    parser: str
    confidence: float
    ambiguity_reasons: List[str] = field(default_factory=list)
    candidates: List[Dict[str, Any]] = field(default_factory=list)
    raw: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "parser": self.parser,
            "confidence": round(float(self.confidence), 4),
            "ambiguity_reasons": list(self.ambiguity_reasons),
            "candidates": list(self.candidates),
            "raw": dict(self.raw),
        }


_GENERIC_QUERY_RE = re.compile(
    r"(看一下|看看|分析一下|情况|表现|变化|增长|对比一下|帮我分析|怎么回事)",
    re.I,
)
_HAS_YEAR_RE = re.compile(r"20\d{2}")


def _normalize_tasks(tasks: Sequence[Task] | None) -> List[Task]:
    out: List[Task] = []
    for item in tasks or []:
        if not isinstance(item, tuple) or len(item) != 2:
            continue
        intent, params = item
        if not isinstance(params, dict):
            params = {}
        out.append(((intent or "").strip().lower(), params))
    return out


def _required_slot_reasons(tasks: Sequence[Task]) -> List[str]:
    reasons: List[str] = []
    for intent, params in tasks:
        if intent == "query":
            has_cond = any(
                params.get(k) not in (None, "", [])
                for k in ("region", "product", "year", "value_min", "value_max")
            )
            if not has_cond:
                reasons.append("query 缺少筛选条件")
        if intent == "merge" and (not params.get("table1") or not params.get("table2")):
            reasons.append("merge 缺少 table1/table2")
        if intent == "switch_table" and not params.get("table_name"):
            reasons.append("switch_table 缺少 table_name")
        if intent in ("nl_sql", "nl_sql_clean"):
            sql = params.get("sql") or params.get("query")
            if not sql or not str(sql).strip():
                reasons.append(f"{intent} 缺少 SQL 文本")
    return reasons


def _candidate_intents_from_query(query: str, primary: Sequence[Task]) -> List[Dict[str, Any]]:
    q = query.strip()
    seen = set()
    cands: List[Dict[str, Any]] = []
    for intent, params in primary:
        if intent and intent not in seen:
            cands.append({"intent": intent, "params": dict(params), "score_hint": 1.0})
            seen.add(intent)

    keyword_map = (
        (r"趋势|变化|走势", "trend"),
        (r"对比|比较|相差", "compare"),
        (r"占比|百分比|贡献率", "proportion"),
        (r"异常|下降|明显", "anomaly"),
        (r"建议|策略|改进", "suggest"),
        (r"查询|筛选|记录|数据", "query"),
        (r"预测|未来", "forecast"),
        (r"归因|贡献度", "attribution"),
    )
    for pat, intent in keyword_map:
        if re.search(pat, q) and intent not in seen:
            cands.append({"intent": intent, "params": {}, "score_hint": 0.45})
            seen.add(intent)
        if len(cands) >= 4:
            break
    return cands[:4]


def build_parse_meta(
    query: str,
    tasks: Sequence[Task] | None,
    parser: str,
    *,
    raw: Dict[str, Any] | None = None,
) -> ParseMeta:
    """
    基于解析输出构造置信度：
    - 规则解析基础置信度较低（覆盖面不足）
    - LLM 解析基础置信度较高（语义泛化更好）
    - 缺槽位、语义泛化词、拆分异常会降分
    """
    norm_tasks = _normalize_tasks(tasks)
    parser = (parser or "unknown").strip().lower()
    base = 0.82 if parser == "llm" else 0.68
    reasons: List[str] = []

    if not norm_tasks:
        reasons.append("未解析出有效任务")
        conf = 0.05
        return ParseMeta(
            parser=parser,
            confidence=conf,
            ambiguity_reasons=reasons,
            candidates=_candidate_intents_from_query(query, []),
            raw=raw or {},
        )

    slot_reasons = _required_slot_reasons(norm_tasks)
    reasons.extend(slot_reasons)

    q = query.strip()
    has_query_condition = any(
        intent == "query"
        and any(params.get(k) not in (None, "", []) for k in ("region", "product", "year", "value_min", "value_max"))
        for intent, params in norm_tasks
    )
    primary_intent = norm_tasks[0][0] if norm_tasks else ""
    if (
        _GENERIC_QUERY_RE.search(q)
        and not _HAS_YEAR_RE.search(q)
        and len(q) <= 14
        and not has_query_condition
        and primary_intent not in {"suggest", "data_quality", "export_report"}
    ):
        reasons.append("问题表述较泛化且缺少限定条件")

    if len(norm_tasks) == 1 and norm_tasks[0][0] == "head":
        if not re.search(r"(前\s*\d+\s*行|预览|head|显示|展示)", q, re.I):
            reasons.append("规则回退到 head，可能与用户真实意图不符")

    if len(norm_tasks) > 1 and not re.search(r"[；;]|并|同时|以及|还有", q):
        reasons.append("解析为多任务，但原问题缺少明显多请求连接词")

    conf = base
    conf -= 0.12 * len(slot_reasons)
    if "问题表述较泛化且缺少限定条件" in reasons:
        conf -= 0.14
    if "规则回退到 head，可能与用户真实意图不符" in reasons:
        conf -= 0.25
    if "解析为多任务，但原问题缺少明显多请求连接词" in reasons:
        conf -= 0.08
    conf = max(0.05, min(0.99, conf))

    return ParseMeta(
        parser=parser,
        confidence=conf,
        ambiguity_reasons=reasons,
        candidates=_candidate_intents_from_query(q, norm_tasks),
        raw=raw or {},
    )
