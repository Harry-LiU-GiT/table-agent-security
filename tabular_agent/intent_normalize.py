# -*- coding: utf-8 -*-
"""
LLM 解析结果统一后处理：合并原 llm_parser._postprocess_llm_result 与 agent._postprocess_parsed，
避免两处规则漂移。
"""

import re
from typing import Dict, List, Optional, Tuple

import pandas as pd

from .table_profile import get_product_col, get_region_col, get_value_col


def _extract_year_from_history(history: Optional[list]) -> Optional[int]:
    if not history:
        return None
    last_user = next((m for m in reversed(history) if m.get("role") == "user"), None)
    if not last_user:
        return None
    content = last_user.get("content") or ""
    m = re.search(r"20\d{2}", content)
    return int(m.group()) if m else None


def _default_revenue_col(df: Optional[pd.DataFrame], schema: Dict) -> str:
    if df is not None and not df.empty:
        c = get_value_col(df, schema, "销售额")
        if c:
            return c
    return "销售额"


def normalize_parsed_tasks(
    tasks: List[Tuple[str, dict]],
    query: str,
    df: Optional[pd.DataFrame],
    schema: Dict,
    history: Optional[list] = None,
) -> List[Tuple[str, dict]]:
    """对 LLM 输出的 [(intent, params), ...] 做统一纠错与补全。"""
    q = query.strip()
    out: List[Tuple[str, dict]] = []
    for intent, params in tasks:
        intent, params = _normalize_one(intent, dict(params), q, df, schema, history)
        out.append((intent, params))
    return out


def _normalize_one(
    intent: str,
    params: dict,
    q: str,
    df: Optional[pd.DataFrame],
    schema: Dict,
    history: Optional[list],
) -> Tuple[str, dict]:
    # ----- 原 llm_parser._postprocess_llm_result -----
    if intent == "shape" and re.search(r"条|记录|数据", q):
        params = {**params, "emphasize_rows": True}

    if intent == "top_bottom":
        if re.search(r"最高|最多|最好", q) and str(params.get("order", "")).lower() == "bottom":
            params = {**params, "order": "top"}
        elif re.search(r"最低|最少|最差", q) and str(params.get("order", "")).lower() == "top":
            params = {**params, "order": "bottom"}
        elif re.search(r"最高|最多|最好", q) and "order" not in params:
            params = {**params, "order": "top"}
        elif re.search(r"最低|最少|最差", q) and "order" not in params:
            params = {**params, "order": "bottom"}

    if intent == "query" and params.get("region") is not None:
        try:
            r = params["region"]
            if isinstance(r, (int, float)) or (isinstance(r, str) and r.isdigit()):
                params = {k: v for k, v in params.items() if k != "region"}
                params["value_min"] = int(float(r))
                params["value_column"] = params.get("value_column") or _default_revenue_col(df, schema)
        except (ValueError, TypeError):
            pass

    if intent == "query" and params.get("region") and "year" not in params and history:
        year = _extract_year_from_history(history)
        if year is not None:
            params = {**params, "year": year}

    if intent == "pivot" and re.search(r"堆叠|叠加", q):
        params = {**params, "chart_style": "stacked"}

    if intent == "compare" and "year" not in params and history:
        year = _extract_year_from_history(history)
        if year is not None:
            params = {**params, "year": year}

    if intent == "groupby" and re.search(r"各地区.*销售情况|销售情况.*各地区|销售表现", q):
        year_m = re.search(r"20\d{2}", q)
        if year_m:
            return "compare", {
                **params,
                "year": int(year_m.group()),
                "group_column": params.get("group_column") or "地区",
                "value_column": params.get("value_column") or _default_revenue_col(df, schema),
            }

    # ----- 原 agent._postprocess_parsed（依赖 df）-----
    if intent in ("query", "filter"):
        region = params.get("region") or params.get("value")
        if region is not None and str(region).replace(".", "").isdigit():
            params["value_min"] = float(region)
            params["value_column"] = params.get("value_column") or _default_revenue_col(df, schema)
            for k in ("region", "value"):
                if k in params:
                    del params[k]
        else:
            region = params.get("region") or params.get("value")
            if region is not None and df is not None and not df.empty:
                region_col = get_region_col(df, schema)
                product_col = get_product_col(df, schema)
                if region_col and product_col and region_col in df.columns and product_col in df.columns:
                    rv = str(region).strip()
                    in_region = rv in df[region_col].astype(str).str.strip().values
                    in_product = rv in df[product_col].astype(str).str.strip().values
                    if in_product and not in_region:
                        params["product"] = rv
                        for k in ("region", "value"):
                            if k in params:
                                del params[k]

    if intent == "compare" and "year" in params:
        if not re.search(r"20\d{2}", q):
            del params["year"]

    if intent == "compare" and not params.get("group_column") and re.search(
        r"20\d{2}\s*年\s*和\s*20\d{2}\s*年|20\d{2}\s*与\s*20\d{2}", q
    ):
        intent = "yoy"
        params = {"value_column": params.get("value_column") or _default_revenue_col(df, schema)}

    if intent == "attribution" and re.search(r"变化情况|变化趋势", q) and not re.search(r"归因|贡献度|为何", q):
        intent = "trend"

    return intent, params


def rewrite_followup_tasks(
    tasks: List[Tuple[str, dict]],
    query: str,
    history: Optional[list],
    schema: Dict,
) -> List[Tuple[str, dict]]:
    """
    多轮追问：如「哪个月份最高」且上一轮为趋势表，将误解析的 top_bottom 改为 trend_extremum。
    原逻辑在 agent.ask，集中到此避免与 rule_parser 分叉。
    """
    cols = schema.get("columns", [])
    last_asst = next((m for m in reversed(history or []) if m.get("role") == "assistant"), None)
    has_trend_result = (
        last_asst
        and isinstance(last_asst.get("result"), pd.DataFrame)
        and not last_asst["result"].empty
    )
    q = query.strip()
    out: List[Tuple[str, dict]] = []
    for intent, params in tasks:
        gc = params.get("group_column")
        if (
            intent == "top_bottom"
            and gc
            and "月" in str(gc)
            and gc not in cols
            and has_trend_result
            and re.search(r"哪个月份?.*最高|哪个月.*最高|最高.*哪个月", q)
        ):
            out.append(
                (
                    "trend_extremum",
                    {"order": "max", "value_col": params.get("value_column")},
                )
            )
        else:
            out.append((intent, params))
    return out
