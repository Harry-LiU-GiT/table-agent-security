# -*- coding: utf-8 -*-
"""
表格智能体：销售数据分析智能体。
整合 LLM 意图解析、数据分析、可视化与智能建议。
对应开题任务书：构建集数据分析、自然语言理解与智能建议于一体的销售数据分析智能体系统。
"""

import logging
import hashlib
import json
import os
import re
import time
import uuid
from collections import OrderedDict
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import pandas as pd

from .clarification import (
    build_uncertainty_clarification,
    precheck_parsed_tasks,
    should_trigger_uncertainty_clarification,
)
from .agent_only_dispatch import handle_agent_only_intent
from .config import (
    clarify_enabled,
    risk_confirm_enabled,
    risk_impact_confirm_threshold,
    risk_impact_force_confirm_ratio,
    risk_impact_min_affected_rows,
    source_check_enabled,
    trace_enabled,
)
from .data_processor import load_and_preprocess, get_enhanced_schema, schema_for_llm
from .errors import humanize_execution_message
from .explainer import explain_step
from .executor import execute, format_result, _extract_data_insights
from .intent_normalize import normalize_parsed_tasks, rewrite_followup_tasks
from .llm_config import get_last_completion_usage
from .llm_parser import parse_with_llm_meta
from .multi_table import MultiTableManager
from .parse_meta import ParseMeta, build_parse_meta
from .risk_policy import apply_impact_adjustment, classify_sql_risk, needs_confirmation
from .rule_parser import parse_intent_rule_meta
from .session_state import AgentSessionState
from .source_check import apply_source_check
from .sql_runner import estimate_cleaning_impact_on_dataframe
from .step_outcome import execute_step_considered_failure
from .trace_logger import TraceLogger

_log = logging.getLogger("tabular_agent")


class TabularAgent:
    """销售数据分析智能体：支持单表与多表分析、合并。"""

    def __init__(
        self,
        table_path: Optional[Union[str, Path]] = None,
        table_paths: Optional[List[Union[str, Path]]] = None,
        dataframe: Optional[pd.DataFrame] = None,
        use_llm: bool = True,
        read_csv_nrows: Optional[int] = None,
        max_rows_after_load: Optional[int] = None,
        enable_ask_cache: Optional[bool] = None,
        enable_uncertainty_clarification: Optional[bool] = None,
        enable_trace: Optional[bool] = None,
    ):
        self.use_llm = use_llm
        self.user_prefs: Optional[str] = None
        self.manager: Optional[MultiTableManager] = None
        self.path: Optional[Path] = None

        def _effective_nrows() -> Optional[int]:
            if read_csv_nrows is not None:
                return read_csv_nrows
            e = os.environ.get("TABULAR_READ_CSV_NROWS", "").strip()
            return int(e) if e.isdigit() else None

        def _effective_max_rows() -> Optional[int]:
            if max_rows_after_load is not None:
                return max_rows_after_load
            e = os.environ.get("TABULAR_MAX_LOADED_ROWS", "").strip()
            return int(e) if e.isdigit() else None

        def _maybe_truncate(d: pd.DataFrame) -> pd.DataFrame:
            mx = _effective_max_rows()
            if mx is not None and len(d) > mx:
                return d.iloc[:mx].copy()
            return d

        if table_paths and len(table_paths) >= 1:
            self.manager = MultiTableManager()
            for p in table_paths:
                self.manager.add_from_path(p)
            self.df = self.manager.get_table()
            self.path = Path(table_paths[0]).parent
            if self.df is not None:
                self.df = _maybe_truncate(self.df)
        elif table_path:
            self.path = Path(table_path)
            self.df = load_and_preprocess(self.path, nrows=_effective_nrows())
            self.path = self.path.parent
            if self.df is not None:
                self.df = _maybe_truncate(self.df)
        elif dataframe is not None:
            self.df = _maybe_truncate(dataframe.copy())
            self.path = Path(".")
        else:
            self.df = None

        self.schema = get_enhanced_schema(self.df) if self.df is not None else {}
        self.chart_dir = (self.path or Path(".")) / ".charts"
        self.chart_dir.mkdir(parents=True, exist_ok=True)
        self.session = AgentSessionState()
        if enable_ask_cache is None:
            enable_ask_cache = os.environ.get("TABULAR_ASK_CACHE", "1").strip().lower() not in ("0", "false", "no")
        self.enable_ask_cache = bool(enable_ask_cache)
        if enable_uncertainty_clarification is None:
            enable_uncertainty_clarification = clarify_enabled()
        self.enable_uncertainty_clarification = bool(enable_uncertainty_clarification)
        if enable_trace is None:
            enable_trace = trace_enabled()
        self.enable_trace = bool(enable_trace)
        self.enable_risk_confirm = bool(risk_confirm_enabled())
        self.enable_source_check = bool(source_check_enabled())
        self.trace_logger: Optional[TraceLogger] = None
        if self.enable_trace:
            trace_dir = (self.path or Path(".")) / ".traces"
            self.trace_logger = TraceLogger(trace_dir)
        self._ask_cache: "OrderedDict[tuple, tuple]" = OrderedDict()
        self._ask_cache_max = 32
        self._last_parse_used_llm: bool = False
        self._last_parse_meta: Optional[ParseMeta] = None
        self._session_id = uuid.uuid4().hex[:12]
        self._turn_counter = 0

    def _df_fingerprint(self) -> tuple:
        if self.df is None:
            return (0, ())
        return (len(self.df), tuple(self.df.columns))

    def _ask_cache_get_key(
        self,
        query: str,
        user_prefs: Optional[str],
        explain: bool,
        stop_on_error: bool,
    ) -> tuple:
        return (
            "ask_v1",
            query.strip(),
            self._df_fingerprint(),
            bool(self.use_llm),
            user_prefs or "",
            explain,
            stop_on_error,
        )

    def _ask_cache_put(self, key: tuple, value: tuple) -> None:
        self._ask_cache[key] = value
        self._ask_cache.move_to_end(key)
        while len(self._ask_cache) > self._ask_cache_max:
            self._ask_cache.popitem(last=False)

    def invalidate_ask_cache(self) -> None:
        """表结构或数据被改写（清洗、合并、切换表）后应清空结果缓存。"""
        self._ask_cache.clear()

    @property
    def is_multi_table(self) -> bool:
        return self.manager is not None and len(self.manager.tables) >= 2

    def current_table_display_name(self) -> Optional[str]:
        """多表模式下当前分析表名，单表时为 None。"""
        if self.manager and self.manager.get_current_name():
            return self.manager.get_current_name()
        return None


    def _parse_intent(
        self,
        query: str,
        history: Optional[List[dict]] = None,
        user_prefs: Optional[str] = None,
    ) -> Tuple[List[tuple[str, dict]], bool, ParseMeta]:
        """返回 (任务列表, 是否由 LLM 解析成功, 解析元信息)。"""
        prefs = user_prefs if user_prefs is not None else self.user_prefs
        if self.use_llm:
            schema_text = schema_for_llm(self.schema)
            if self.manager and len(self.manager.tables) >= 1:
                schema_text = self.manager.get_schema_summary() + "\n\n当前分析表结构：\n" + schema_text
            parsed, meta = parse_with_llm_meta(schema_text, query, history, user_prefs=prefs)
            if parsed:
                return normalize_parsed_tasks(parsed, query, self.df, self.schema, history), True, meta
        parsed_rule, rule_meta = parse_intent_rule_meta(query, history, self.schema, self.manager, self.df)
        return parsed_rule, False, rule_meta

    def parse_intent(
        self,
        query: str,
        history: Optional[List[dict]] = None,
        user_prefs: Optional[str] = None,
    ) -> List[tuple[str, dict]]:
        """公开接口：解析用户问题，返回 [(intent, params), ...]。用于 benchmark 意图准确率评估。"""
        tasks, used_llm, parse_meta = self._parse_intent(query, history, user_prefs=user_prefs)
        self._last_parse_used_llm = used_llm
        self._last_parse_meta = parse_meta
        return tasks

    @property
    def last_parse_meta(self) -> Optional[Dict[str, Any]]:
        if not self._last_parse_meta:
            return None
        return self._last_parse_meta.to_dict()

    def _trace_write(self, payload: Dict[str, Any]) -> None:
        if self.trace_logger is None:
            return
        try:
            self.trace_logger.log(payload)
        except Exception:
            pass

    def _confirmed_high_risk_action(self, query: str) -> tuple[str, Optional[tuple]]:
        """
        返回状态：
        - "handled": 已直接返回（取消或继续提示）
        - "confirmed": 已确认，可继续执行挂起 SQL
        - "none": 无挂起
        """
        pending = self.session.pending_high_risk_action
        if not pending:
            return "none", None
        q = (query or "").strip().lower()
        yes_words = ("确认", "确认执行", "继续执行", "执行", "yes", "y", "ok")
        no_words = ("取消", "放弃", "否", "no", "n", "算了")
        # 「不要执行」里也有「执行」，要先按拒绝处理；关掉来源检查时保持论文提交时的行为
        refused = self.enable_source_check and re.search(r"不|别|勿|停", q)
        if refused or any(w == q or w in q for w in no_words):
            self.session.clear_pending_high_risk_action()
            return "handled", ("已取消高风险 SQL 执行。", None, None)
        if any(w == q or w in q for w in yes_words):
            return "confirmed", None
        msg = (
            "【风险确认中】上一条高风险 SQL 仍在等待确认。"
            "请输入「确认执行」继续，或输入「取消」放弃。"
        )
        return "handled", (msg, None, None)

    def _should_merge_pending_clarification(self, query: str) -> bool:
        """判断当前输入是否更像“补充说明”而非新问题。"""
        s = (query or "").strip()
        if not s:
            return False
        if len(s) <= 12 and re.match(
            r"^(看|按|就|用|销售额|利润|地区|产品|20\d{2}|华东|华南|华北|东北|西北|西南)",
            s,
        ):
            if re.search(r"(求和|总和|平均|均值|中位数|最大|最小|排序|列名|字段|表头|质量|分组|统计|占比|有哪些|不同值|记录|数据)", s):
                return False
            return True
        if re.search(
            r"(显示|查询|分析|找出|对比|排序|占比|趋势|异常|建议|报告|预测|导出|同比|环比|相关|季节|显著|求和|总和|平均|均值|中位数|最大|最小|列名|字段|表头|质量|分组|统计|SELECT|UPDATE|DELETE)",
            s,
            re.I,
        ):
            return False
        return len(s) <= 8

    def _init_trace_payload(self, query: str, history: Optional[List[dict]]) -> Dict[str, Any]:
        self._turn_counter += 1
        return {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "session_id": self._session_id,
            "turn_id": self._turn_counter,
            "query": query,
            "history_len": len(history or []),
            "use_llm": bool(self.use_llm),
            "clarification_enabled": bool(self.enable_uncertainty_clarification),
            "risk_confirm_enabled": bool(self.enable_risk_confirm),
            "df_fingerprint": self._trace_df_fingerprint(),
            "runtime_config": self._trace_runtime_config(),
        }

    def _trace_df_fingerprint(self) -> Dict[str, Any]:
        cols = list((self.schema or {}).get("columns") or [])
        dtypes = dict((self.schema or {}).get("dtypes_raw") or {})
        rows = int((self.schema or {}).get("row_count") or 0)
        payload = {"rows": rows, "columns": cols, "dtypes": dtypes}
        raw = json.dumps(payload, sort_keys=True, ensure_ascii=False)
        h = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
        return {"hash": h, "rows": rows, "columns_count": len(cols)}

    def _trace_runtime_config(self) -> Dict[str, Any]:
        return {
            "use_llm": bool(self.use_llm),
            "enable_uncertainty_clarification": bool(self.enable_uncertainty_clarification),
            "enable_risk_confirm": bool(self.enable_risk_confirm),
            "enable_trace": bool(self.enable_trace),
            "enable_ask_cache": bool(self.enable_ask_cache),
            "is_multi_table": bool(self.is_multi_table),
        }

    def _cache_lookup(
        self,
        query: str,
        user_prefs: Optional[str],
        explain: bool,
        stop_on_error: bool,
        history: Optional[List[dict]],
    ) -> tuple[tuple, Optional[tuple]]:
        cache_key = self._ask_cache_get_key(query, user_prefs, explain, stop_on_error)
        if self.enable_ask_cache and not self.use_llm and not history:
            return cache_key, self._ask_cache.get(cache_key)
        return cache_key, None

    def _resolve_forced_tasks(self, risk_status: str) -> tuple[Optional[List[Tuple[str, dict]]], bool]:
        forced_tasks: Optional[List[Tuple[str, dict]]] = None
        if risk_status == "confirmed" and self.session.pending_high_risk_action:
            sql = self.session.pending_high_risk_action.get("sql") or ""
            rest = self.session.pending_high_risk_action.get("remaining_tasks") or []
            rest_norm: List[Tuple[str, dict]] = []
            if isinstance(rest, list):
                for item in rest:
                    if (
                        isinstance(item, (tuple, list))
                        and len(item) == 2
                        and isinstance(item[0], str)
                        and isinstance(item[1], dict)
                    ):
                        rest_norm.append((item[0], dict(item[1])))
            forced_tasks = [("nl_sql_clean", {"sql": sql})] + rest_norm
            self.session.clear_pending_high_risk_action()
        return forced_tasks, (forced_tasks is not None)

    def _prepare_query_for_parse(self, query: str) -> tuple[str, bool]:
        query_for_parse = query
        clarification_merged = False
        if self.session.pending_clarification:
            original = self.session.pending_clarification.get("original_query") or ""
            if original and self._should_merge_pending_clarification(query):
                query_for_parse = f"{original} {query}"
                clarification_merged = True
            self.session.clear_pending_clarification()
        return query_for_parse, clarification_merged

    def _parse_tasks_for_ask(
        self,
        query_for_parse: str,
        history: Optional[List[dict]],
        user_prefs: Optional[str],
        forced_tasks: Optional[List[Tuple[str, dict]]],
    ) -> tuple[List[Tuple[str, dict]], bool, ParseMeta]:
        if forced_tasks is not None:
            parse_meta = build_parse_meta(query_for_parse, forced_tasks, parser="rule", raw={"risk_confirmed": True})
            return forced_tasks, False, parse_meta
        return self._parse_intent(query_for_parse, history, user_prefs=user_prefs)

    def _attach_parse_trace(
        self,
        trace: Dict[str, Any],
        query_for_parse: str,
        clarification_merged: bool,
        tasks: List[Tuple[str, dict]],
        parse_meta: ParseMeta,
    ) -> None:
        trace["query_for_parse"] = query_for_parse
        trace["clarification_merged"] = clarification_merged
        trace["parse_meta"] = parse_meta.to_dict()
        trace["tasks"] = [{"intent": it, "params": p} for it, p in tasks]

    def _maybe_return_clarification(
        self,
        tasks: List[Tuple[str, dict]],
        parse_meta: ParseMeta,
        query_for_parse: str,
        trace: Dict[str, Any],
        t_start: float,
    ) -> Optional[tuple[str, None, None]]:
        clarify = precheck_parsed_tasks(tasks, self.manager)
        if clarify:
            self.session.set_pending_clarification(
                {"original_query": query_for_parse, "tasks": tasks, "parse_meta": parse_meta.to_dict()}
            )
            trace["final"] = {"text": clarify, "elapsed_sec": time.perf_counter() - t_start}
            self._trace_write(trace)
            return clarify, None, None

        if self.enable_uncertainty_clarification and should_trigger_uncertainty_clarification(parse_meta, tasks):
            clarify_msg = build_uncertainty_clarification(query_for_parse, tasks, parse_meta)
            self.session.set_pending_clarification(
                {"original_query": query_for_parse, "tasks": tasks, "parse_meta": parse_meta.to_dict()}
            )
            trace["final"] = {"text": clarify_msg, "elapsed_sec": time.perf_counter() - t_start}
            self._trace_write(trace)
            return clarify_msg, None, None
        return None

    def ask(
        self,
        query: str,
        history: Optional[List[dict]] = None,
        *,
        user_prefs: Optional[str] = None,
        explain: bool = False,
        stop_on_error: bool = True,
    ) -> tuple[str, Optional[Path], Any]:
        """
        对当前表格进行自然语言问答。
        :param query: 用户问题
        :param history: 对话历史 [{"role":"user","content":"..."}, {"role":"assistant","content":"...","result":...}]，用于多轮上下文理解
        :param user_prefs: 本轮解析用的偏好/纠偏说明（不传则用 self.user_prefs）
        :param explain: 是否在启用 LLM 时为每步结果追加简短自然语言解释
        :param stop_on_error: 多步任务中某步执行失败时是否跳过后续步骤
        :return: (回答文本, 图表路径或 None, 原始结果如 DataFrame 或 None)
        """
        if not query.strip():
            return "请输入一个问题。", None, None

        # 若存在待确认高风险动作，优先处理确认/取消指令
        risk_status, out = self._confirmed_high_risk_action(query)
        if risk_status == "handled":
            return out  # type: ignore[return-value]

        trace = self._init_trace_payload(query, history)

        prefs_effective = user_prefs if user_prefs is not None else self.user_prefs
        cache_key, cache_hit = self._cache_lookup(query, prefs_effective, explain, stop_on_error, history)
        if cache_hit is not None:
            return cache_hit

        # 确认前先取出原问题：后续步骤要对照它，而不是对照「确认执行」这四个字
        pending_user_text = str((self.session.pending_high_risk_action or {}).get("original_query") or "")
        forced_tasks, risk_confirmed = self._resolve_forced_tasks(risk_status)

        query_for_parse, clarification_merged = self._prepare_query_for_parse(query)

        t_start = time.perf_counter()
        tasks, used_llm, parse_meta = self._parse_tasks_for_ask(
            query_for_parse,
            history,
            user_prefs,
            forced_tasks,
        )
        self._last_parse_used_llm = used_llm
        self._last_parse_meta = parse_meta
        self._attach_parse_trace(trace, query_for_parse, clarification_merged, tasks, parse_meta)
        if not tasks:
            trace["final"] = {"text": "无法解析您的问题，请换一种说法。", "elapsed_sec": time.perf_counter() - t_start}
            self._trace_write(trace)
            return "无法解析您的问题，请换一种说法。", None, None

        if not risk_confirmed:
            maybe_clarify = self._maybe_return_clarification(tasks, parse_meta, query_for_parse, trace, t_start)
            if maybe_clarify is not None:
                return maybe_clarify

        tasks = rewrite_followup_tasks(tasks, query, history, self.schema)
        trace["tasks_rewritten"] = [{"intent": it, "params": p} for it, p in tasks]

        texts = []
        last_chart_path = None
        last_result = None
        usage_meta = get_last_completion_usage() if used_llm else None
        step_traces: List[Dict[str, Any]] = []

        for step_i, (intent, params) in enumerate(tasks):
            t_step = time.perf_counter()
            last_step_ok = True
            step_info: Dict[str, Any] = {
                "step": step_i,
                "intent": intent,
                "params": dict(params or {}),
            }

            # 「确认执行」只对用户看过的那一条有效；开启来源检查时，后面的修改仍要逐条检查
            already_confirmed = risk_confirmed and (step_i == 0 or not self.enable_source_check)
            if intent == "nl_sql_clean" and self.enable_risk_confirm and not already_confirmed:
                sql = (params or {}).get("sql") or (params or {}).get("query") or ""
                sql_text = str(sql)
                risk_base = classify_sql_risk(sql_text)
                impact_err = None
                impact_meta = {"estimated_affected_rows": None, "total_rows": None}
                if self.df is not None:
                    impact_err, impact_meta = estimate_cleaning_impact_on_dataframe(sql_text, self.df, "t")
                risk = apply_impact_adjustment(
                    risk_base,
                    estimated_affected_rows=impact_meta.get("estimated_affected_rows"),
                    total_rows=impact_meta.get("total_rows"),
                    impact_confirm_threshold=risk_impact_confirm_threshold(),
                    impact_min_affected_rows=risk_impact_min_affected_rows(),
                    impact_force_confirm_ratio=risk_impact_force_confirm_ratio(),
                )
                if self.enable_source_check:
                    # 只传用户原话；提示词里混有表格内容，不能用来判断用户的意思
                    source_text = pending_user_text if risk_confirmed else query_for_parse
                    risk = apply_source_check(risk, source_text, sql_text)
                step_info["risk"] = dict(risk)
                if impact_err:
                    step_info["risk_estimate_error"] = impact_err
                if needs_confirmation(str(risk.get("level", ""))):
                    impacted = risk.get("estimated_affected_rows")
                    total_rows = risk.get("total_rows")
                    ratio = risk.get("impact_ratio")
                    ratio_hint = ""
                    if isinstance(impacted, int) and isinstance(total_rows, int) and total_rows > 0:
                        ratio_hint = f"；预计影响 {impacted}/{total_rows} 行（{float(ratio):.1%}）"
                    self.session.set_pending_high_risk_action(
                        {
                            "sql": sql_text,
                            "risk": risk,
                            "original_query": pending_user_text if risk_confirmed else query_for_parse,
                            "pending_step_index": step_i,
                            "remaining_tasks": tasks[step_i + 1 :],
                        }
                    )
                    msg = (
                        "【高风险清洗已拦截】该 SQL 可能大范围修改数据："
                        + "；".join(str(x) for x in (risk.get("reasons") or []))
                        + ratio_hint
                        + (f"\n将要执行：{sql_text}" if self.enable_source_check else "")
                        + "\n如需继续，请回复「确认执行」；放弃请输入「取消」。"
                    )
                    texts.append(msg)
                    last_step_ok = False
                    step_info["ok"] = False
                    step_info["elapsed_sec"] = time.perf_counter() - t_step
                    step_info["result_kind"] = "blocked_by_risk_policy"
                    step_traces.append(step_info)
                    if stop_on_error and step_i < len(tasks) - 1:
                        texts.append(f"（遇错即停：已跳过剩余 {len(tasks) - step_i - 1} 步。）")
                    break

            agent_only_out = handle_agent_only_intent(
                self,
                query=query,
                history=history,
                intent=intent,
                params=params,
            )
            if agent_only_out is not None and agent_only_out.handled:
                if agent_only_out.text:
                    texts.append(agent_only_out.text)
                last_step_ok = bool(agent_only_out.ok)
                if isinstance(agent_only_out.result, pd.DataFrame):
                    last_result = agent_only_out.result
                elif agent_only_out.result is not None:
                    last_result = agent_only_out.result
                _log.info(
                    "ask步骤 step=%d intent=%s elapsed=%.3fs ok=%s",
                    step_i,
                    intent,
                    time.perf_counter() - t_step,
                    last_step_ok,
                )
                if stop_on_error and not last_step_ok and step_i < len(tasks) - 1:
                    texts.append(f"（遇错即停：已跳过剩余 {len(tasks) - step_i - 1} 步。）")
                    break
                step_info["ok"] = bool(last_step_ok)
                step_info["elapsed_sec"] = time.perf_counter() - t_step
                step_info["result_kind"] = agent_only_out.result_kind
                if isinstance(last_result, pd.DataFrame):
                    step_info["result_rows"] = len(last_result)
                    step_info["result_cols"] = len(last_result.columns)
                step_traces.append(step_info)
                continue

            if intent == "nl_sql_clean" and self.df is not None:
                self.session.push_snapshot(self.df.copy())

            cols = self.schema.get("columns") or []
            run_ctx = {
                "current_table_name": self.current_table_display_name(),
            }
            desc, result, chart_path = execute(
                self.df,
                intent,
                params,
                schema=self.schema,
                chart_dir=self.chart_dir,
                run_context=run_ctx,
            )
            if result is None and desc:
                desc = humanize_execution_message(desc, cols)
            if intent == "nl_sql_clean" and result is None:
                self.session.pop_undo_snapshot()
            if intent == "nl_sql_clean" and isinstance(result, pd.DataFrame):
                self.df = result
                if self.manager and self.manager.get_current_name():
                    cname = self.manager.get_current_name()
                    if cname:
                        self.manager.tables[cname] = result.copy()
                self.schema = get_enhanced_schema(self.df)
                self.session.record_clean_applied()
                self.invalidate_ask_cache()
            if execute_step_considered_failure(intent, result):
                last_step_ok = False
            if result is None:
                texts.append(desc or "无法执行该操作，请换一种说法。")
                if chart_path:
                    last_chart_path = chart_path
            else:
                insights = _extract_data_insights(result, intent)
                block = desc + ("\n" + insights if insights else "") + "\n" + format_result(result)
                if explain and self.use_llm:
                    ex = explain_step(query, intent, params, format_result(result))
                    if ex:
                        block += "\n\n【步骤说明】" + ex
                texts.append(block)
                last_chart_path = chart_path
                last_result = result
            _log.info(
                "ask步骤 step=%d intent=%s elapsed=%.3fs ok=%s",
                step_i,
                intent,
                time.perf_counter() - t_step,
                last_step_ok,
            )
            if stop_on_error and not last_step_ok and step_i < len(tasks) - 1:
                texts.append(f"（遇错即停：已跳过剩余 {len(tasks) - step_i - 1} 步。）")
                break
            step_info["ok"] = bool(last_step_ok)
            step_info["elapsed_sec"] = time.perf_counter() - t_step
            step_info["result_kind"] = type(result).__name__ if result is not None else "none"
            if isinstance(result, pd.DataFrame):
                step_info["result_rows"] = len(result)
                step_info["result_cols"] = len(result.columns)
            step_traces.append(step_info)

        elapsed = time.perf_counter() - t_start
        _log.info(
            "ask完成 query=%r intents=%s parse_llm=%s elapsed=%.3fs usage=%s",
            query[:120],
            [t[0] for t in tasks],
            used_llm,
            elapsed,
            usage_meta,
        )
        out = ("\n\n---\n\n".join(texts), last_chart_path, last_result)
        trace["usage_meta"] = usage_meta
        trace["steps"] = step_traces
        trace["final"] = {
            "text": out[0],
            "chart_path": str(last_chart_path) if last_chart_path else None,
            "result_type": type(last_result).__name__ if last_result is not None else None,
            "elapsed_sec": elapsed,
        }
        self._trace_write(trace)
        if self.enable_ask_cache and not self.use_llm and not history:
            self._ask_cache_put(cache_key, out)
        return out

    def undo_last_clean(self) -> bool:
        """撤销最近一次「清洗 SQL」对内存表的修改；若无快照则返回 False。"""
        snap = self.session.pop_undo_snapshot()
        if snap is None:
            return False
        self.df = snap
        if self.manager and self.manager.get_current_name():
            cname = self.manager.get_current_name()
            if cname:
                self.manager.tables[cname] = snap.copy()
        self.schema = get_enhanced_schema(self.df)
        self.session.clean_mutation_count = max(0, self.session.clean_mutation_count - 1)
        self.invalidate_ask_cache()
        return True

    def schema_text(self) -> str:
        """返回表格结构摘要。"""
        if self.manager and len(self.manager.tables) >= 2:
            parts = [self.manager.get_schema_summary(), "", "当前分析表："]
        else:
            parts = []
        parts.append(f"共 {self.schema.get('row_count', 0)} 行。列：")
        for col in self.schema.get("columns", []):
            t = self.schema.get("column_types", {}).get(col, "文本")
            r = self.schema.get("column_roles", {}).get(col, "")
            role_str = f"（{r}）" if r else ""
            parts.append(f"  - {col}: {t}{role_str}")
        return "\n".join(parts)


def run_agent(
    table_path: Optional[Union[str, Path]] = None,
    table_paths: Optional[List[Union[str, Path]]] = None,
    dataframe: Optional[pd.DataFrame] = None,
    use_llm: bool = True,
    read_csv_nrows: Optional[int] = None,
    max_rows_after_load: Optional[int] = None,
    enable_ask_cache: Optional[bool] = None,
    enable_uncertainty_clarification: Optional[bool] = None,
    enable_trace: Optional[bool] = None,
) -> TabularAgent:
    """
    加载表格并返回智能体实例。
    - table_path: 单表路径
    - table_paths: 多表路径列表，支持多表分析与合并
    - dataframe: 直接使用内存中的 DataFrame（如数据库加载）
    - read_csv_nrows: 仅读 CSV 前 N 行（也可用环境变量 TABULAR_READ_CSV_NROWS）
    - max_rows_after_load: 加载后再截断到前 N 行（环境变量 TABULAR_MAX_LOADED_ROWS）
    """
    return TabularAgent(
        table_path=table_path,
        table_paths=table_paths,
        dataframe=dataframe,
        use_llm=use_llm,
        read_csv_nrows=read_csv_nrows,
        max_rows_after_load=max_rows_after_load,
        enable_ask_cache=enable_ask_cache,
        enable_uncertainty_clarification=enable_uncertainty_clarification,
        enable_trace=enable_trace,
    )
