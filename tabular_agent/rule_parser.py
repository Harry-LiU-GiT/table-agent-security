# -*- coding: utf-8 -*-
"""规则意图解析（从 agent 拆出）。"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from .intent_catalog import MERGE_TABLE_ALIASES
from .parse_meta import ParseMeta, build_parse_meta

def parse_query_content(q: str, schema: dict, df=None) -> tuple[str, dict]:
    """解析查询表格内容的意图，提取地区、产品、年份、数值条件。"""
    params = {}
    roles = schema.get("column_roles", {})
    cols = schema.get("columns") or []

    def _col(role: str):
        for c, r in roles.items():
            if r == role:
                return c
        return None

    def _match_value_from_data(role: str) -> Optional[str]:
        col = _col(role)
        if df is None or not col or col not in getattr(df, "columns", []):
            return None
        try:
            vals = df[col].dropna().astype(str).str.strip().unique().tolist()
        except Exception:
            return None
        vals = [v for v in vals if len(v) >= 2 and v.lower() not in ("nan", "none")]
        for v in sorted(vals, key=len, reverse=True)[:2000]:
            if v and v in q:
                return v
        return None

    region_names = ["华东", "华南", "华北", "东北", "西北", "西南", "北京", "上海", "广州", "深圳"]
    # 提取「XX地区」中的地区名，先消耗「查询」「找出」等动词再捕获
    region_m = re.search(r"(?:查询|找出|筛选)\s*([\u4e00-\u9fa5]{2,4})地区", q)
    if region_m:
        params["region"] = region_m.group(1).strip()
    if "region" not in params:
        for r in region_names:
            if r in q:
                params["region"] = r
                break
    if "region" not in params:
        data_region = _match_value_from_data("地区")
        if data_region:
            params["region"] = data_region
    product_names = ["电子产品", "服装", "家居用品", "电子", "家居"]
    for p in product_names:
        if p in q:
            params["product"] = p
            break
    if "product" not in params:
        data_product = _match_value_from_data("产品类别")
        if data_product:
            params["product"] = data_product
    year_m = re.search(r"20\d{2}", q)
    if year_m:
        params["year"] = int(year_m.group())
    explicit_col = next((c for c in cols if str(c) in q), None)
    if explicit_col:
        value_col = explicit_col
    elif "利润" in q:
        value_col = _col("利润") or _col("销售额")
    elif "数量" in q:
        value_col = "数量" if "数量" in schema.get("columns", []) else (_col("销售额") or _col("利润"))
    elif "单价" in q:
        value_col = "单价" if "单价" in schema.get("columns", []) else (_col("销售额") or _col("利润"))
    else:
        value_col = _col("销售额") or _col("利润")
    num = None
    yi_m = re.search(r"(\d+)\s*亿", q)
    qianwan_m = re.search(r"(\d+)\s*千万", q)
    wan_m = re.search(r"(\d+)\s*万", q)
    if yi_m:
        num = int(yi_m.group(1)) * 100_000_000
    elif qianwan_m:
        num = int(qianwan_m.group(1)) * 10_000_000
    elif wan_m:
        num = int(wan_m.group(1)) * 10000
    else:
        num_m = re.search(r"(\d+(?:\.\d+)?)", q) if re.search(r"大于|超过|以上|不低于|高于|小于|低于|以下|不超过", q) else re.search(r"(\d{5,})", q)
        if num_m:
            raw_num = float(num_m.group(1))
            num = int(raw_num) if raw_num.is_integer() else raw_num
    if num is not None and value_col:
        if re.search(r"大于|超过|以上|不低于|高于", q):
            params["value_min"] = num
            params["value_column"] = value_col
        elif re.search(r"小于|低于|以下|不超过", q):
            params["value_max"] = num
            params["value_column"] = value_col
    return "query", params


def _match_english_intent(q: str, col_by_role) -> Optional[tuple[str, dict]]:
    """英文为主的短问句（避免与中文规则抢匹配）。"""
    n_cn = len(re.findall(r"[\u4e00-\u9fff]", q))
    if not re.search(r"[A-Za-z]{3,}", q) or n_cn > max(10, len(q) // 2):
        return None
    s = q.strip()
    m = re.search(r"show\s+(?:the\s+)?first\s+(\d+)\s+rows?", s, re.I)
    if m:
        return "head", {"n": int(m.group(1))}
    m = re.search(r"^(?:preview|peek)\s*(?:first\s+)?(\d+)\s*rows?\b", s, re.I)
    if m:
        return "head", {"n": int(m.group(1))}
    if re.search(r"^preview\b", s, re.I):
        return "head", {"n": 10}
    if re.search(r"\b(list|show)\s+columns?\b|\bcolumn\s+names?\b|\bwhat\s+columns\b", s, re.I):
        return "columns", {}
    if re.search(r"\bhow\s+many\s+rows\b|\brow\s+count\b|\bnumber\s+of\s+records?\b", s, re.I):
        return "shape", {"emphasize_rows": True}
    if re.search(r"\b(shape|dimensions?|size)\s+of\s+(?:the\s+)?(table|data)\b", s, re.I):
        return "shape", {}
    if re.search(r"\b(describe|summary\s+statistics?|statistical\s+summary)\b", s, re.I):
        return "describe", {}
    if re.search(r"\byoy\b|year[\s-]*over[\s-]*year|yearly\s+growth", s, re.I):
        vc = col_by_role("销售额") or col_by_role("利润")
        return "yoy", {"value_column": vc}
    if re.search(r"\b(trend|time\s+series)\b", s, re.I) and re.search(r"sales|revenue|amount", s, re.I):
        ym = re.search(r"20\d{2}", s)
        year = int(ym.group()) if ym else None
        vc = col_by_role("销售额") or col_by_role("利润")
        return "trend", {"year": year, "value_column": vc}
    if re.search(r"\b(compare|comparison)\b", s, re.I) and re.search(r"region|area|product", s, re.I):
        ym = re.search(r"20\d{2}", s)
        year = int(ym.group()) if ym else None
        gc = col_by_role("地区") or col_by_role("产品类别")
        vc = col_by_role("销售额")
        return "compare", {"group_column": gc, "value_column": vc, "year": year}
    return None


def _match_followup_intent(q: str, history, schema: dict) -> Optional[tuple[str, dict]]:
    """多轮追问意图：依赖上一轮 assistant 结果。"""
    last_asst = next((m for m in reversed(history) if m.get("role") == "assistant"), None) if history else None
    if not (last_asst and last_asst.get("result") is not None):
        return None
    last_result = last_asst.get("result")
    last_user = next((m for m in reversed(history) if m.get("role") == "user"), None)
    last_user_content = (last_user.get("content") or "") if last_user else ""

    # 追问「哪个月份最高」：结合上一轮趋势结果
    if re.search(
        r"哪个月份?.*最高|哪个月.*最高|最高.*哪个月|which\s+month.*(highest|max|best)|highest\s+selling\s+month",
        q,
        re.I,
    ):
        if isinstance(last_result, pd.DataFrame) and not last_result.empty:
            cols = list(last_result.columns)
            num_cols = [c for c in cols if pd.api.types.is_numeric_dtype(last_result[c])]
            month_col = next((c for c in cols if "月" in str(c) or c == "月份" or c == "_month"), None)
            if not month_col and hasattr(last_result.index, "name") and last_result.index.name:
                month_col = last_result.index.name
            # 单列趋势用 value_col；多列（pivot）用 sum
            if len(num_cols) == 1:
                val_col = num_cols[0]
            else:
                val_col = None  # 表示对多列求和
            if month_col or num_cols:
                return "trend_extremum", {"order": "max", "month_col": month_col, "value_col": val_col, "multi_col": len(num_cols) > 1}

    # 追问「XX地区表现如何」：结合上一轮对比（如「分析2022年各地区」）推断 region + year
    if re.search(r"表现如何|怎么样|如何", q):
        region_names = ["华东", "华南", "华北", "东北", "西北", "西南", "北京", "上海", "广州", "深圳"]
        region_in_q = next((r for r in region_names if r in q), None)
        if region_in_q:
            year_m = re.search(r"20\d{2}", last_user_content)
            year = int(year_m.group()) if year_m else None
            return "query", {"region": region_in_q, "year": year}

    if re.search(r"继续|再|同样|拆分|细化|深入", q):
        if "按" in q or "地区" in q or "产品" in q:
            roles = schema.get("column_roles", {})
            gc = next((c for c, r in roles.items() if r == "地区"), None) or next((c for c, r in roles.items() if r == "产品类别"), None)
            if gc and gc in q:
                vc = next((c for c, r in roles.items() if r == "销售额"), None) or "销售额"
                return "compare", {"group_column": gc, "value_column": vc}
            if "产品" in q:
                return "compare", {"group_column": next((c for c, r in roles.items() if r == "产品类别"), "产品类别"), "value_column": next((c for c, r in roles.items() if r == "销售额"), "销售额")}
            if "地区" in q:
                return "compare", {"group_column": next((c for c, r in roles.items() if r == "地区"), "地区"), "value_column": next((c for c, r in roles.items() if r == "销售额"), "销售额")}
    return None


def _match_multi_table_intent(q: str, manager) -> Optional[tuple[str, dict]]:
    """多表场景专用意图。"""
    if not (manager and len(manager.tables) >= 1):
        return None

    # 表列表/概况优先
    if re.search(r"加载了什么表|加载了哪些表|都加载了|每个表的概况|每个表都有什么|表概况|输出.*概况", q):
        return "tables_overview", {}
    if re.search(r"有哪些表|有哪些已加载|已加载.*表|表列表|list.*table", q, re.I):
        return "list_tables", {}

    # 合并、关联
    if len(manager.tables) >= 2 and re.search(
        r"(合并|关联|连接|join|merge|两张?表.*并|两个表.*并|把.*两张?表.*并|把.*两个表.*并)",
        q,
        re.I,
    ):
        names = list(manager.tables.keys())
        t1, t2 = names[0], names[1] if len(names) > 1 else names[0]
        for alias, real in sorted(MERGE_TABLE_ALIASES.items(), key=lambda x: -len(x[0])):
            if real not in names:
                continue
            if alias in q:
                if t1 == real:
                    t2 = next((x for x in names if x != real), names[-1])
                else:
                    t1, t2 = real, next((x for x in names if x != real), names[0])
                break
        for n in names:
            if n in q:
                if t1 == n:
                    t2 = next((x for x in names if x != n), names[-1])
                else:
                    t1, t2 = n, next((x for x in names if x != n), names[0])
                break
        how = "outer" if re.search(r"全|外|outer", q, re.I) else "inner"
        params = {"table1": t1, "table2": t2, "how": how}
        try:
            common_cols = set(manager.tables[t1].columns) & set(manager.tables[t2].columns)
            m_on = re.search(r"(?:按|根据|使用)\s*([A-Za-z0-9_\u4e00-\u9fa5]+)\s*(?:列|字段)?", q)
            if m_on:
                c = str(m_on.group(1)).strip()
                if c in common_cols:
                    params["on"] = [c]
        except Exception:
            pass
        return "merge", params

    if re.search(r"切换|使用.*表|分析.*表", q):
        for n in manager.tables:
            if n in q:
                return "switch_table", {"table_name": n}
        return "list_tables", {}
    return None


def parse_intent_rule(query: str, history, schema: dict, manager, df) -> list:
    """规则兜底：当 LLM 不可用时使用。支持多请求拆分。"""
    q = query.strip()
    mt_hit = _match_multi_table_intent(q, manager)
    if mt_hit and re.search(
        r"(合并|关联|连接|join|merge|两张?表.*并|两个表.*并|把.*两张?表.*并|把.*两个表.*并|切换|加载了什么表|有哪些表|表列表|都加载了)",
        q,
        re.I,
    ):
        return [mt_hit]

    # 多请求拆分：优先按分号；若仍是单句，再按连接词拆分（避开“合并”中的“并”）
    parts = [p.strip() for p in re.split(r"[；;]", q) if p.strip()]
    if len(parts) == 1:
        parts = [
            p.strip()
            for p in re.split(
                r"并且|同时|还有|以及|然后|并(?=分析|查看|查询|统计|导出|预测|排序|筛选|找|看|对比|比较|计算)",
                q,
            )
            if p.strip()
        ]
        if len(parts) == 1:
            parts = [q]
    if len(parts) > 1:
        return [_parse_single_intent_rule(p, history, schema, manager, df) for p in parts]
    return [_parse_single_intent_rule(q, history, schema, manager, df)]


def parse_intent_rule_meta(
    query: str,
    history,
    schema: dict,
    manager,
    df,
) -> tuple[list, ParseMeta]:
    """规则解析 + 置信度元信息。"""
    tasks = parse_intent_rule(query, history, schema, manager, df)
    raw = {"multi_task_count": len(tasks)}
    meta = build_parse_meta(query, tasks, parser="rule", raw=raw)
    return tasks, meta

def _parse_single_intent_rule(query: str, history, schema: dict, manager, df) -> tuple[str, dict]:
    """单条意图的规则解析。"""
    q = query.strip()
    followup_hit = _match_followup_intent(q, history, schema)
    if followup_hit:
        return followup_hit
    cols = schema.get("columns") or []
    roles = schema.get("column_roles", {})

    def col_by_role(role: str) -> Optional[str]:
        for c, r in roles.items():
            if r == role:
                return c
        return None

    en_hit = _match_english_intent(q, col_by_role)
    if en_hit:
        return en_hit

    # 清洗 SQL / 只读 SQL / 表格导出 / What-if（优先匹配）
    if re.match(r"^\s*UPDATE\s+", q, re.I) or re.match(r"^\s*DELETE\s+", q, re.I):
        return "nl_sql_clean", {"sql": q.strip()}
    if re.search(r"^\s*SELECT\s+", q, re.I) and re.search(r"\bFROM\b", q, re.I):
        return "nl_sql", {"sql": q.strip()}
    if re.search(r"导出.*csv|下载.*csv|保存.*csv|导出为\s*csv", q, re.I):
        return "export_table_csv", {}
    if re.search(r"导出.*excel|下载.*xlsx|保存.*excel|导出为\s*excel", q, re.I):
        return "export_table_excel", {}
    if re.search(r"如果|假如|假设|what\s*[- ]?if", q, re.I) and (
        "%" in q or re.search(r"提高|增加|降低|减少|上升|下降|增长|下滑", q)
    ):
        pct_m = re.search(r"([+-]?\d+(?:\.\d+)?)\s*%", q)
        pct_val = float(pct_m.group(1)) if pct_m else None
        if pct_val is not None:
            if re.search(r"降低|减少|下降|下滑", q):
                pct_val = -abs(pct_val)
            elif re.search(r"提高|增加|上升|增长", q):
                pct_val = abs(pct_val)
        region_names = ["华东", "华南", "华北", "东北", "西北", "西南", "北京", "上海", "广州", "深圳"]
        reg = next((r for r in region_names if r in q), None)
        vc = col_by_role("销售额") or col_by_role("利润")
        rc = col_by_role("地区")
        if reg and pct_val is not None and vc and rc:
            return "what_if", {
                "region": reg,
                "pct_change": pct_val,
                "value_column": vc,
                "region_column": rc,
            }
        if reg and vc and rc and pct_val is None:
            return "what_if", {
                "region": reg,
                "pct_change": 10.0,
                "value_column": vc,
                "region_column": rc,
            }

    # 专业分析（优先于通用趋势/对比，避免误匹配）
    if re.search(r"帕累托|80.*20|贡献.*80", q):
        gc = col_by_role("产品类别") if re.search(r"产品|类别", q) else col_by_role("地区")
        gc = gc or col_by_role("地区") or col_by_role("产品类别")
        return "pareto", {"group_column": gc, "value_column": col_by_role("销售额")}
    if re.search(r"利润率|利润.*销售额", q):
        gc = col_by_role("地区") if "地区" in q else col_by_role("产品类别")
        gc = gc or col_by_role("产品类别") or col_by_role("地区")
        return "profit_margin", {"group_column": gc}
    if re.search(r"环比|环比增长|月度环比", q):
        year = int(m.group()) if (m := re.search(r"20\d{2}", q)) else None
        return "mom", {"value_column": col_by_role("销售额") or col_by_role("利润"), "year": year}
    if re.search(r"相关性|相关系数|相关分析", q):
        return "correlation", {}
    if re.search(r"季节性|季节分解|趋势.*季节", q):
        year = int(m.group()) if (m := re.search(r"20\d{2}", q)) else None
        return "seasonal", {"value_column": col_by_role("销售额"), "year": year}
    if re.search(r"数据质量|缺失值|重复值|质量报告", q):
        return "data_quality", {}
    if re.search(r"显著性|显著.*差异|差异.*显著|t检验|anova", q, re.I):
        gc = col_by_role("产品类别") if "产品" in q else col_by_role("地区")
        gc = gc or col_by_role("地区") or col_by_role("产品类别")
        vc = col_by_role("利润") if "利润" in q else col_by_role("销售额")
        vc = vc or col_by_role("销售额") or col_by_role("利润")
        return "significance", {"group_column": gc, "value_column": vc}
    if re.search(r"预测|未来.*销售|下月|下季度", q):
        n = 3
        if m := re.search(r"未来\s*(\d+)|(\d+)\s*期|(\d+)\s*个月", q):
            n = int(m.group(1) or m.group(2) or m.group(3))
        return "forecast", {"value_column": col_by_role("销售额"), "n": n}
    if re.search(r"变化归因|贡献度|为何.*变化|归因", q):
        year = int(m.group()) if (m := re.search(r"20\d{2}", q)) else None
        return "attribution", {"value_column": col_by_role("销售额"), "group_column": col_by_role("地区") or col_by_role("产品类别"), "year": year}
    if re.search(r"导出.*报告|生成报告|保存报告|报告导出", q):
        return "export_report", {}
    if re.search(r"同比|同比增长|年增长率|yoy", q, re.I):
        return "yoy", {"value_column": col_by_role("销售额") or col_by_role("利润")}

    # 趋势：仅当问题含「各地区」「各产品」「按地区」等时按维度分组；不含「同比」时匹配
    if re.search(r"趋势|变化情况|变化|增长情况|增长趋势", q) and not re.search(r"同比", q):
        year = int(m.group()) if (m := re.search(r"20\d{2}", q)) else None
        gc = None
        if re.search(r"各地区|各产品|按地区|按产品|地区.*趋势|产品.*趋势", q):
            gc = col_by_role("地区") or col_by_role("产品类别") or "地区"
        return "trend", {"year": year, "group_column": gc, "value_column": col_by_role("销售额") or "销售额"}

    # 占比：问题含「产品」时 group=产品类别，含「地区」时 group=地区
    if re.search(r"占比|百分比|占.*多少|贡献率", q):
        gc = col_by_role("产品类别") if re.search(r"产品|类别", q) else col_by_role("地区")
        gc = gc or col_by_role("地区") or col_by_role("产品类别")
        vc = col_by_role("销售额") if "销售" in q else col_by_role("利润")
        vc = vc or col_by_role("销售额") or col_by_role("利润")
        return "proportion", {"group_column": gc, "value_column": vc}

    # 建议（优先于对比，避免「根据销售情况提出建议」被误解析为 compare）
    if re.search(r"建议|优化.*策略|策略.*建议|改进", q):
        return "suggest", {}

    # 年份对比：2022年和2023年的销售额对比 → yoy（同比增长）
    if re.search(r"20\d{2}\s*年\s*和\s*20\d{2}\s*年.*对比|20\d{2}\s*与\s*20\d{2}.*对比", q):
        return "yoy", {"value_column": col_by_role("销售额") or col_by_role("利润")}

    # 对比（含「XX和YY相差多少」）
    if re.search(r"对比|比较|不同.*销售|各地区|各产品|销售情况|相差|地区表现|产品表现", q) and not re.search(r"分组统计|按.*分组", q):
        year = int(m.group()) if (m := re.search(r"20\d{2}", q)) else None
        return "compare", {"group_column": col_by_role("地区") or col_by_role("产品类别"), "value_column": col_by_role("销售额"), "year": year}

    # 异常
    if re.search(r"下降|异常|哪些月份", q):
        year = None
        m = re.search(r"20\d{2}", q)
        if m:
            year = int(m.group())
        return "anomaly", {"year": year, "value_column": col_by_role("销售额")}

    # 最高/最低：问题含「销售额」用销售额，含「利润」用利润；含「地区」用地区，含「产品」用产品类别
    if re.search(r"最高|最低|最好|最差|利润.*(最高|最多)", q):
        top = "最高" in q or "最多" in q or "最好" in q
        vc = col_by_role("销售额") if "销售" in q else col_by_role("利润")
        vc = vc or col_by_role("利润") or col_by_role("销售额")
        gc = col_by_role("地区") if "地区" in q else col_by_role("产品类别")
        gc = gc or col_by_role("产品类别") or col_by_role("地区")
        n = 5
        if m := re.search(r"前\s*(\d+)\s*个|top\s*(\d+)|(\d+)\s*个", q, re.I):
            n = int(m.group(1) or m.group(2) or m.group(3))
        return "top_bottom", {"group_column": gc, "value_column": vc, "order": "top" if top else "bottom", "n": n}

    # 表格内容查询：查询、筛选、找出...的数据（含「XX的销售记录」等，优先于 head）
    if re.search(r"查询|查下|查一下|筛选|找出|的数据|的记录|销售记录|销售数据|订单|给我看|看看", q):
        return parse_query_content(q, schema, df)

    # 描述统计（在 head 之前，避免被误解析）
    if re.search(r"描述统计|describe|统计描述|概览", q, re.I):
        return "describe", {}

    # 前几行
    if re.search(r"前\s*(\d+)\s*行|显示\s*前|预览|head", q, re.I):
        m = re.search(r"前\s*(\d+)\s*行|(\d+)\s*行", q)
        n = int(m.group(1) or m.group(2)) if m else 10
        return "head", {"n": n}

    # 列名
    if re.search(r"有哪些列|列名|columns|表头|字段", q, re.I):
        return "columns", {}

    # 形状 / 总条数
    if re.search(r"多少行|多少条|多少笔|一共多少|总共有多少|总行数|记录数|形状|几行几列|有多少条|几条数据", q, re.I):
        return "shape", {"emphasize_rows": bool(re.search(r"条|记录|数据", q))}

    # 求和/平均
    if re.search(r"销额.*(求和|总和|sum)", q, re.I):
        return "sum", {"column": col_by_role("销售额"), "value_column": col_by_role("销售额")}
    for col in cols:
        if col in q:
            if re.search(r"求和|总和|sum", q, re.I):
                return "sum", {"column": col, "value_column": col}
            if re.search(r"平均|均值|mean", q, re.I):
                return "mean", {"column": col, "value_column": col}

    # 分组
    if re.search(r"按.*分组|分组统计", q):
        if re.search(r"产品|商品|类别", q):
            gc = col_by_role("产品类别") or col_by_role("地区") or (cols[0] if cols else None)
        else:
            gc = col_by_role("地区") or col_by_role("产品类别") or (cols[0] if cols else None)
        vc = col_by_role("利润") if "利润" in q else col_by_role("销售额")
        vc = vc or col_by_role("销售额") or col_by_role("利润")
        return "groupby", {"group_column": gc, "value_column": vc}

    # 排序：问题含「利润」用利润列，含「销售额」用销售额
    if re.search(r"排序|从高到低|从低到高|按.*排", q):
        asc = bool(re.search(r"升序|从低到高|从小到大", q))
        n = None
        m = re.search(r"前\s*(\d+)\s*条|top\s*(\d+)|(\d+)\s*条", q, re.I)
        if m:
            n = int(m.group(1) or m.group(2) or m.group(3))
        vc = col_by_role("利润") if "利润" in q else col_by_role("销售额")
        vc = vc or col_by_role("销售额") or col_by_role("利润")
        return "sort", {"sort_column": vc, "ascending": asc, "n": n}

    # 多表：表列表、概况（优先于「有哪些」→ unique，避免「有哪些已加载的表」被误解析）
    mt_hit = _match_multi_table_intent(q, manager)
    if mt_hit and mt_hit[0] in {"tables_overview", "list_tables"}:
        return mt_hit

    # 唯一值：有哪些地区、有哪些产品
    if re.search(r"有哪些|有哪几种|不同.*值|唯一|不重复", q):
        col = col_by_role("地区") or col_by_role("产品类别")
        for c in cols:
            if c in q:
                col = c
                break
        return "unique", {"column": col}

    # 最大最小值
    if re.search(r"最大.*最小|最高.*最低|极值|范围", q):
        return "max_min", {"column": col_by_role("销售额") or col_by_role("利润")}

    # 交叉透视：地区×产品
    if re.search(r"交叉|透视|地区.*产品|产品.*地区|矩阵", q):
        return "pivot", {"index_column": col_by_role("地区"), "columns_column": col_by_role("产品类别"), "value_column": col_by_role("销售额")}

    # 中位数
    if re.search(r"中位数|中值|median", q, re.I):
        return "median", {"column": col_by_role("销售额") or col_by_role("利润")}

    # 同比增长
    if re.search(r"同比|同比增长|年增长率|yoy", q, re.I):
        return "yoy", {"value_column": col_by_role("销售额") or col_by_role("利润")}

    # 多表：合并、关联、切换（list_tables/tables_overview 已提前至「有哪些」之前）
    mt_hit = _match_multi_table_intent(q, manager)
    if mt_hit:
        return mt_hit

    return "head", {"n": 10}
