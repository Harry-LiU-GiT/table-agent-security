# -*- coding: utf-8 -*-
"""
仅由 Agent 层处理的意图分发（不进入 execution.execute）：
- trend_extremum（依赖上一轮结果）
- tables_overview / list_tables / switch_table / merge（多表会话管理）
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import pandas as pd

from .config import merge_confidence_threshold
from .data_processor import get_enhanced_schema
from .intent_catalog import resolve_merge_pair


@dataclass
class AgentOnlyStepOutcome:
    handled: bool
    ok: bool
    text: Optional[str]
    result: Any = None
    result_kind: str = "text"


def _trend_extremum_from_history(history: Optional[List[dict]], params: Dict[str, Any]) -> AgentOnlyStepOutcome:
    last_asst = next((m for m in reversed(history or []) if m.get("role") == "assistant"), None)
    if last_asst and isinstance(last_asst.get("result"), pd.DataFrame):
        df_prev = last_asst["result"]
        vc = params.get("value_col")
        multi = params.get("multi_col", False)
        num_cols = [c for c in df_prev.columns if pd.api.types.is_numeric_dtype(df_prev[c])]
        if multi and len(num_cols) > 1:
            total = df_prev[num_cols].sum(axis=1)
            best_idx = total.idxmax()
            month_display = df_prev.loc[best_idx, "月份"] if "月份" in df_prev.columns else best_idx
            return AgentOnlyStepOutcome(
                handled=True,
                ok=True,
                text=f"根据上一轮趋势分析，销售额最高的月份是：{month_display}（合计：{total[best_idx]:,.0f}）",
                result=df_prev,
                result_kind="history_dataframe",
            )
        if vc and vc in df_prev.columns:
            row = df_prev.loc[df_prev[vc].idxmax()]
            mc = params.get("month_col")
            month_val = row.get(mc, row.name) if mc else row.name
            return AgentOnlyStepOutcome(
                handled=True,
                ok=True,
                text=f"根据上一轮趋势分析，{vc}最高的月份是：{month_val}（{vc}：{row[vc]:,.0f}）",
                result=df_prev,
                result_kind="history_dataframe",
            )
        if num_cols:
            total = df_prev[num_cols].sum(axis=1)
            best_idx = total.idxmax()
            month_display = df_prev.loc[best_idx, "月份"] if "月份" in df_prev.columns else best_idx
            return AgentOnlyStepOutcome(
                handled=True,
                ok=True,
                text=f"根据上一轮趋势分析，销售额最高的月份是：{month_display}（合计：{total[best_idx]:,.0f}）",
                result=df_prev,
                result_kind="history_dataframe",
            )
        return AgentOnlyStepOutcome(
            handled=True,
            ok=False,
            text="无法从上一轮结果中提取月份极值。",
            result=None,
            result_kind="none",
        )

    return AgentOnlyStepOutcome(
        handled=True,
        ok=False,
        text="无法从上一轮结果中提取月份极值，请先进行趋势分析。",
        result=None,
        result_kind="none",
    )


def _handle_multi_table_intent(agent: Any, query: str, intent: str, params: Dict[str, Any]) -> Optional[AgentOnlyStepOutcome]:
    if intent == "tables_overview" and agent.manager:
        return AgentOnlyStepOutcome(
            handled=True,
            ok=True,
            text=agent.manager.get_tables_overview(),
            result_kind="text",
        )
    if intent == "list_tables" and agent.manager:
        return AgentOnlyStepOutcome(
            handled=True,
            ok=True,
            text=agent.manager.get_schema_summary(),
            result_kind="text",
        )
    if intent == "switch_table" and agent.manager:
        name = params.get("table_name")
        if name and agent.manager.set_current(name):
            agent.df = agent.manager.get_table()
            agent.schema = get_enhanced_schema(agent.df)
            agent.invalidate_ask_cache()
            return AgentOnlyStepOutcome(
                handled=True,
                ok=True,
                text=f"已切换到表「{name}」。",
                result_kind="text",
            )
        return AgentOnlyStepOutcome(
            handled=True,
            ok=False,
            text="表不存在或切换失败。",
            result_kind="text",
        )
    if intent == "merge" and agent.manager:
        t1, t2 = params.get("table1"), params.get("table2")
        names = list(agent.manager.tables.keys())
        t1, t2 = resolve_merge_pair(t1, t2, names)
        qlow = (query or "").strip()
        for n in names:
            if n in qlow:
                if t1 == n:
                    t2 = next((x for x in names if x != n), names[-1])
                else:
                    t1, t2 = n, next((x for x in names if x != n), names[0])
                break
        how = params.get("how", "inner")
        join_on = params.get("on")
        if isinstance(join_on, str) and join_on.strip():
            join_on = [join_on.strip()]
        if isinstance(join_on, list):
            join_on = [str(x).strip() for x in join_on if str(x).strip()]
        else:
            join_on = None
        if t1 and t2 and t1 in names and t2 in names:
            if join_on is None:
                plan = agent.manager.suggest_join_plan(t1, t2)
                if plan.get("method") == "join":
                    conf = float(plan.get("confidence") or 0.0)
                    if conf < merge_confidence_threshold():
                        cands = plan.get("candidates") or []
                        top = []
                        for c in cands[:3]:
                            top.append(f"{c.get('column')}({float(c.get('score', 0)):.2f})")
                        hint = "、".join(top) if top else "无明确候选键"
                        return AgentOnlyStepOutcome(
                            handled=True,
                            ok=False,
                            text=(
                                "【需要澄清】两表可连接字段的置信度较低，自动合并风险较大。"
                                f"候选键：{hint}。请明确使用哪一列进行关联。"
                            ),
                            result_kind="none",
                        )
            try:
                name, merged = agent.manager.merge(t1, t2, on=join_on, how=how)
                agent.df = merged
                agent.schema = get_enhanced_schema(agent.df)
                agent.invalidate_ask_cache()
                return AgentOnlyStepOutcome(
                    handled=True,
                    ok=True,
                    text=f"已合并「{t1}」与「{t2}」，生成表「{name}」（{merged.shape[0]} 行 × {merged.shape[1]} 列）。",
                    result=merged,
                    result_kind="dataframe",
                )
            except Exception as e:
                return AgentOnlyStepOutcome(
                    handled=True,
                    ok=False,
                    text=f"合并失败：{e}",
                    result_kind="none",
                )
        return AgentOnlyStepOutcome(
            handled=True,
            ok=False,
            text="请指定要合并的两张表。",
            result_kind="none",
        )
    return None


def handle_agent_only_intent(
    agent: Any,
    *,
    query: str,
    history: Optional[List[dict]],
    intent: str,
    params: Dict[str, Any],
) -> Optional[AgentOnlyStepOutcome]:
    intent = (intent or "").strip().lower()
    if intent == "trend_extremum":
        return _trend_extremum_from_history(history, params)
    return _handle_multi_table_intent(agent, query, intent, params)
