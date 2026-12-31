# -*- coding: utf-8 -*-
"""
自然语言解析模块：利用 LLM（GPT-4o-mini）解析用户自然语言输入，
将指令转化为可执行的分析任务。
对应开题任务书：实现自然语言指令的语义理解与任务解析。
"""

import json
import re
from typing import Any, Dict, Optional, Tuple

import pandas as pd

from .intent_catalog import ALL_PARSER_INTENTS, INTENTS_SORTED_FOR_PROMPT, is_allowed_intent, normalize_intent
from .llm_config import call_chat, is_llm_available
from .parse_meta import ParseMeta, build_parse_meta

# 兼容外部引用：与 intent_catalog.ALL_PARSER_INTENTS 一致
INTENTS = sorted(ALL_PARSER_INTENTS)

PARSE_PROMPT = """你是一个销售数据分析助手。根据用户问题和表格结构，输出一个 JSON 对象表示要执行的分析任务。

表格结构：
{schema}
{context}

用户问题：{query}
{user_prefs_block}

请输出 JSON（只输出 JSON，不要其他文字）：

复杂问题（含多个子问题、多步分析）请拆分为 tasks 数组逐步执行；简单单问可只输出单个 intent。

若用户问题包含多个分析请求（用「并」「同时」「还有」「以及」等连接），输出 tasks 数组：
{{
  "tasks": [
    {{"intent": "意图类型", "params": {{...}}}},
    {{"intent": "意图类型", "params": {{...}}}}
  ]
}}

若仅一个请求，输出单个 intent 和 params：
{{
  "intent": "意图类型",
  "params": {{
    "column": "列名（如需）",
    "group_column": "分组列（如地区、产品类别）",
    "value_column": "数值列（如销售额、利润）",
    "year": 年份数字（如 2023，用于趋势/筛选）,
    "n": 数字（如前几行、top几）,
    "op": "eq/gt/lt/contains"（筛选时）,
    "value": "筛选值"
  }}
}}

意图类型说明：
- head: 预览、前几行
- columns: 有哪些列、列名
- shape: 多少行多少列；若用户问「多少条」「多少条数据」「总共有多少条」等，必须设置 emphasize_rows: true
- sum/mean: 某列求和/平均
- groupby: 按某列分组统计
- trend: 分析某年销售额变化趋势、变化情况；「分析XX年各地区销售额的变化情况/变化趋势」→trend（不是 attribution）；仅当问题明确说「各地区」「各产品」「按地区」等时才设置 group_column，否则不设
- compare: 对比不同地区/产品的销售表现
- anomaly: 检测哪些月份销售额下降、异常
- top_bottom: 找出利润最高/最低的产品/地区；最高/最多/最好 → order: "top"；最低/最少/最差 → order: "bottom"
- filter: 筛选某年、某地区等
- query: 查询表格内容。华东地区的数据→region；电子产品的销售/XX产品的记录→product（产品类别，不要用region）；销售额大于10万/1亿→value_min+value_column；销售额在X万到Y万之间→value_min+value_max+value_column；params 可含 region/product/year/value_column/value_min/value_max
- describe: 统计描述
- suggest: 根据销售情况提出建议
- sort: 按某列排序；params: sort_column, ascending, n
- unique: 某列有哪些不同值；params: column
- proportion: 各地区/产品占比；params: group_column, value_column
- max_min: 某列最大最小值；params: column
- pivot: 交叉透视（地区×产品）；params: index_column, columns_column, value_column；若用户要堆叠柱状图则 chart_style: "stacked"，否则热力图可省略或 chart_style: "heatmap"
- median: 中位数；params: column
- yoy: 同比增长；params: value_column
- list_tables: 有哪些表、已加载的表（简要列表）
- tables_overview: 都加载了什么表、每个表都有什么内容、输出每个表的概况、每张表的详细描述（需列名、类型、行数列数等）
- pareto: 帕累托分析、80/20、贡献80%的类别；params: group_column, value_column
- profit_margin: 利润率、利润/销售额、各产品利润率；params: group_column
- mom: 环比、环比增长率、月度环比；params: value_column, year
- correlation: 相关性、相关系数、销售额和利润的相关性；params: col1, col2 或留空得相关矩阵
- seasonal: 季节性、季节性分解、趋势季节残差；params: value_column, year
- data_quality: 数据质量、缺失值、重复值、数据质量报告
- significance: 显著性检验、差异是否显著、t检验、ANOVA；params: group_column, value_column
- forecast: 预测、未来销售额、下月预测；params: value_column, n（期数）
- attribution: 变化归因、贡献度、销售额为何变化；params: value_column, group_column, year。注意：「变化情况」「变化趋势」→trend；「变化归因」「贡献度」「为何变化」→attribution
- export_report: 导出报告、生成报告、保存报告（HTML 综合分析报告）
- export_table_csv: 导出表格、下载 CSV、保存为 csv（当前加载的完整数据表）
- export_table_excel: 导出 Excel、下载 xlsx
- what_if: 如果/假设某地区销售额提高或降低 X% 对总销售额的影响；params: region 或 region_name（地区名）, pct_change（数字，可为负）, value_column 可选, region_column 可选
- nl_sql: 用 SQL 查询、写一条查询；仅允许 SELECT；当前表在 SQL 中表名为 t；params: sql（完整 SELECT 语句）
- nl_sql_clean: 数据清洗、修正、去重删除、批量替换空值等需改表时；仅允许 UPDATE t SET ... 或 DELETE FROM t WHERE ...（DELETE 必须带 WHERE，删全表可用 WHERE 1=1）；会写回当前分析表；params: sql（单条语句）
- trend_extremum: 用户追问「哪个月份最高」「销售额最高的月份」等，且上一轮是趋势分析时使用；params: order: "max"
- compare: 各地区的销售情况、销售表现、对比 → compare（不是 groupby），需传 year 若问题含年份。注意：「2022年和2023年的销售额对比」→ yoy（不是 compare），params: value_column
- merge: table1/table2 必须是实际表名。若用户说「销售表」「销售」→sales_multi，「产品表」「产品」→products

多轮对话说明：若提供了「最近对话」上下文，用户可能使用指代（如「继续」「再分析」「按XX拆分」「上面的」「同样」等）。
请结合上一轮的分析内容理解当前问题，补全缺失参数（如 group_column、value_column、year 等）。追问「XX地区表现如何」时，继承上一轮用户问题中的 year。
若上下文中包含「上一轮助手返回表」的结构摘要（列名、dtypes、形状），追问如「哪个月份最高」「按销售额排序」等必须严格依据该表中的实际列名选择 group_column、value_column、sort_column，不可臆造列名。若表中有「月份」列且用户问月份极值，优先输出 intent 为 trend_extremum（order: max）。

intent 字段必须是下列英文标识符之一（大小写不敏感，禁止编造）：
{allowed_intents}

只输出 JSON。"""


def _describe_dataframe_for_parser(df: pd.DataFrame, max_cols: int = 40) -> str:
    """上一轮助手返回的 DataFrame 结构摘要，供多轮追问解析（列名、dtype、形状、小样本）。"""
    n, m = df.shape
    cols = list(df.columns)
    shown = cols[:max_cols]
    dtype_parts = []
    for c in shown:
        dtype_parts.append(f"{c}:{df[c].dtype}")
    extra = f"；…共{m}列" if m > max_cols else ""
    idx_note = ""
    if df.index.name:
        idx_note = f"；索引名={df.index.name}"
    elif not isinstance(df.index, pd.RangeIndex):
        idx_note = "；索引非默认RangeIndex"
    sample = ""
    if n > 0 and m > 0:
        sample = df.head(2).to_string(max_cols=10, max_colwidth=12)
        if len(sample) > 600:
            sample = sample[:600] + "…"
    return (
        f"形状 {n}×{m}；列名顺序 {shown}{extra}；dtypes {', '.join(dtype_parts)}{idx_note}\n"
        f"前两行样本：\n{sample}"
    )


def _format_history_context(messages: list, max_turns: int = 2) -> str:
    """从对话历史提取最近几轮，生成给 LLM 的上下文（含上一轮结果表结构）。"""
    if not messages or not isinstance(messages, list):
        return ""
    turns = []
    for m in messages[-max_turns * 2 :]:
        role = m.get("role", "")
        content = m.get("content", "")
        if not content and role != "assistant":
            continue
        if role == "user":
            turns.append(f"用户：{content}")
        elif role == "assistant":
            result = m.get("result")
            block = content[:400] if content else "（无文本）"
            if isinstance(result, pd.DataFrame) and not result.empty:
                struct = _describe_dataframe_for_parser(result)
                turns.append(
                    f"助手：{block}\n【上一轮助手返回表】\n{struct}"
                )
            elif isinstance(result, pd.DataFrame) and result.empty:
                turns.append(f"助手：{block}\n【上一轮助手返回表：空表】")
            else:
                turns.append(f"助手：{block}")
    if not turns:
        return ""
    return "最近对话：\n" + "\n".join(turns) + "\n\n"


def _format_user_prefs_block(user_prefs: Optional[str]) -> str:
    """用户长期偏好 / 纠偏说明，注入解析提示。"""
    if not user_prefs or not str(user_prefs).strip():
        return ""
    return "\n用户偏好与纠偏（请严格遵守）：\n" + str(user_prefs).strip() + "\n"


def _parse_llm_json_text(text: Optional[str]) -> Optional[Dict[str, Any]]:
    if not text:
        return None
    try:
        m = re.search(r"\{[\s\S]*\}", text)
        if m:
            return json.loads(m.group())
    except json.JSONDecodeError:
        pass
    return None


def _tasks_from_parsed_dict(parsed: Dict[str, Any]) -> Optional[list]:
    """校验 intent 必须在 ALL_PARSER_INTENTS；非法项丢弃，全部非法则 None。"""
    tasks = parsed.get("tasks")
    if isinstance(tasks, list) and tasks:
        out = []
        for t in tasks:
            if not isinstance(t, dict):
                continue
            intent = normalize_intent(t.get("intent") or "")
            raw_params = t.get("params")
            params = raw_params if isinstance(raw_params, dict) else {}
            if is_allowed_intent(intent):
                out.append((intent, params))
        return out if out else None
    intent = normalize_intent(parsed.get("intent", ""))
    raw_params = parsed.get("params")
    params = raw_params if isinstance(raw_params, dict) else {}
    if is_allowed_intent(intent):
        return [(intent, params)]
    return None


def _call_openai(
    schema_text: str,
    query: str,
    history: Optional[list] = None,
    user_prefs: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """调用 LLM 解析用户意图，返回原始 JSON 字典或 None。"""
    context = _format_history_context(history) if history else ""
    prefs_block = _format_user_prefs_block(user_prefs)
    prompt = PARSE_PROMPT.format(
        schema=schema_text,
        context=context,
        query=query,
        user_prefs_block=prefs_block,
        allowed_intents=INTENTS_SORTED_FOR_PROMPT,
    )
    text = call_chat([{"role": "user", "content": prompt}], temperature=0.1)
    return _parse_llm_json_text(text)


def _call_openai_retry_short(query: str) -> Optional[Dict[str, Any]]:
    """首次 JSON 无效或 intent 全被拒时，短提示重试一次。"""
    fix = (
        "你是表格分析任务解析器。请仅输出一个 JSON 对象，不要其它文字。\n"
        '单任务：{"intent": "...", "params": {}}\n'
        '或多任务：{"tasks": [{"intent": "...", "params": {}}]}\n\n'
        f"用户问题：{query}\n\n"
        "intent 必须是以下之一（小写）：\n"
        f"{INTENTS_SORTED_FOR_PROMPT}"
    )
    text = call_chat([{"role": "user", "content": fix}], temperature=0.0)
    return _parse_llm_json_text(text)


def parse_with_llm(
    schema_text: str,
    query: str,
    history: Optional[list] = None,
    user_prefs: Optional[str] = None,
) -> Optional[list]:
    """
    使用 LLM 解析用户问题，返回 [(intent, params), ...] 或 None（解析失败时）。
    结构化纠错由 agent 侧 intent_normalize.normalize_parsed_tasks 统一完成。
    :param history: 对话历史 [{"role":"user","content":"..."}, {"role":"assistant","content":"...","result":...}]
    """
    tasks, _ = parse_with_llm_meta(schema_text, query, history=history, user_prefs=user_prefs)
    return tasks


def parse_with_llm_meta(
    schema_text: str,
    query: str,
    history: Optional[list] = None,
    user_prefs: Optional[str] = None,
) -> Tuple[Optional[list], ParseMeta]:
    """
    返回 (tasks, parse_meta)。
    tasks 为 [(intent, params), ...] 或 None。
    """
    raw1 = _call_openai(schema_text, query, history, user_prefs=user_prefs)
    out = _tasks_from_parsed_dict(raw1) if raw1 else None
    used_retry = False
    raw2 = None
    if out is None and is_llm_available():
        raw2 = _call_openai_retry_short(query.strip())
        out = _tasks_from_parsed_dict(raw2) if raw2 else None
        used_retry = raw2 is not None
    raw_payload = {"first": raw1, "retry": raw2, "used_retry": used_retry}
    meta = build_parse_meta(query, out or [], parser="llm", raw=raw_payload)
    return out, meta
