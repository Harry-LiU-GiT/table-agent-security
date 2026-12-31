# -*- coding: utf-8 -*-
"""
任务执行调度（原 executor 主体）。

按意图分支实现各分析/可视化；可进一步拆分为 handlers_basic / handlers_analysis 等子模块。
"""

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from ..analyzer import (
    anomaly_detection,
    compare_analysis,
    trend_analysis,
    top_bottom_analysis,
    query_content,
    sort_data,
    unique_values,
    proportion_analysis,
    max_min_analysis,
    pivot_analysis,
    median_analysis,
    yoy_analysis,
    pareto_analysis,
    profit_margin_analysis,
    mom_analysis,
    correlation_analysis,
    seasonal_decomposition,
    significance_test,
    simple_forecast,
    change_attribution,
    what_if_regional_boost,
)
from ..data_processor import data_quality_report
from ..report_exporter import export_report
from ..sql_runner import run_cleaning_sql_on_dataframe, run_safe_sql_on_dataframe
from ..visualizer import (
    plot_bar,
    plot_line,
    plot_trend_multi,
    plot_pie,
    plot_heatmap,
    plot_stacked_bar,
    pivot_to_stacked_long,
)
from ..suggester import generate_suggestions
from .handlers_basic import execute_basic_intent


def execute(
    df: pd.DataFrame,
    intent: str,
    params: Optional[dict] = None,
    schema: Optional[Dict] = None,
    chart_dir: Optional[Path] = None,
    run_context: Optional[Dict[str, Any]] = None,
) -> Tuple[str, Any, Optional[Path]]:
    """
    执行一种意图，返回 (描述, 结果, 图表路径)。
    结果可能是 DataFrame、标量或 dict；图表路径在生成可视化时非空。
    run_context：可选 {"current_table_name": str}，用于多表场景下清洗/提示文案。
    """
    params = params or {}
    schema = schema or {}
    run_context = run_context or {}
    intent = intent.strip().lower()

    basic_out = execute_basic_intent(df, intent, params, _format_num)
    if basic_out is not None:
        return basic_out

    # ----- 排序 -----
    if intent == "sort":
        sort_col = params.get("column") or params.get("sort_column") or params.get("value_column")
        asc = params.get("ascending", False)
        n = params.get("n")
        desc, res = sort_data(df, schema, sort_column=sort_col, ascending=asc, n=n)
        return desc, res, None

    # ----- 唯一值 -----
    if intent == "unique":
        col = params.get("column") or params.get("group_column")
        desc, res = unique_values(df, schema, column=col)
        return desc, res, None

    # ----- 占比 -----
    if intent == "proportion":
        gc = params.get("group_column") or params.get("column")
        vc = params.get("value_column")
        desc, res = proportion_analysis(df, schema, group_column=gc, value_column=vc)
        chart_path = None
        if chart_dir and not res.empty and len(res.columns) >= 2:
            names_c = gc if gc and gc in res.columns else res.columns[0]
            vals_c = vc if vc and vc in res.columns else res.columns[1]
            chart_path = plot_pie(res, names_col=names_c, values_col=vals_c, title=desc, save_path=chart_dir / "proportion.html")
        return desc, res, chart_path

    # ----- 最大最小值 -----
    if intent == "max_min":
        col = params.get("column") or params.get("value_column")
        desc, res = max_min_analysis(df, schema, column=col)
        return desc, res, None

    # ----- 交叉透视 -----
    if intent == "pivot":
        idx = params.get("index_column") or params.get("group_column")
        cols = params.get("columns_column")
        val = params.get("value_column")
        chart_style = (params.get("chart_style") or params.get("visualization") or "heatmap").strip().lower()
        desc, res = pivot_analysis(df, schema, index_col=idx, columns_col=cols, value_col=val)
        chart_path = None
        if chart_dir and not res.empty:
            if chart_style in ("stacked", "stack", "堆叠"):
                long_df = pivot_to_stacked_long(res)
                if long_df is not None and not long_df.empty:
                    chart_path = plot_stacked_bar(
                        long_df, "类别", "数值", "系列", title=desc, save_path=chart_dir / "pivot_stacked.html"
                    )
            else:
                chart_path = plot_heatmap(res, title=desc, save_path=chart_dir / "pivot_heatmap.html")
        return desc, res, chart_path

    # ----- 中位数 -----
    if intent == "median":
        col = params.get("column") or params.get("value_column")
        desc, res = median_analysis(df, schema, column=col)
        return desc, res, None

    # ----- 同比增长 -----
    if intent == "yoy":
        vc = params.get("value_column")
        desc, res = yoy_analysis(df, schema, value_column=vc)
        return desc, res, None

    if intent == "filter" or intent == "query":
        year = params.get("year")
        region = params.get("region") or params.get("value")
        product = params.get("product")
        value_col = params.get("value_column")
        value_min = params.get("value_min")
        value_max = params.get("value_max")
        if (intent == "query") or year or region or product or value_min is not None or value_max is not None:
            desc, sub = query_content(
                df, schema,
                region=region, product=product, year=year,
                value_col=value_col, value_min=value_min, value_max=value_max,
            )
            return desc, sub, None
        col = params.get("column")
        op = params.get("op")
        val = params.get("value")
        if col and col in df.columns and op and val is not None:
            if op == "eq":
                sub = df[df[col] == val]
            elif op == "contains":
                sub = df[df[col].astype(str).str.contains(str(val), na=False)]
            else:
                return "不支持的筛选条件。", None, None
            return f"筛选结果（{len(sub)} 行）：", sub, None
        return "请指定查询条件（如地区、产品、年份、销售额范围）。", None, None

    # ----- 销售分析：趋势 -----
    if intent == "trend":
        year = params.get("year")
        group_col = params.get("group_column")
        value_col = params.get("value_column")
        desc, res = trend_analysis(df, schema, year=year, group_col=group_col, value_col=value_col)
        if res.empty:
            return desc, res, None
        chart_path = None
        if chart_dir and not res.empty:
            # 多系列（pivot 后）：月份列+地区列，需设 index 供 plot_trend_multi
            if "月份" in res.columns and len(res.columns) > 1 and all(pd.api.types.is_numeric_dtype(res[c]) for c in res.columns if c != "月份"):
                chart_df = res.set_index("月份")
                chart_path = plot_trend_multi(chart_df, title=desc, save_path=chart_dir / "trend.html")
            else:
                res_display = res.reset_index() if hasattr(res.index, 'name') else res
                x_col = res_display.columns[0]
                y_cols = [c for c in res_display.columns[1:] if c in res_display.columns and pd.api.types.is_numeric_dtype(res_display[c])]
                if not y_cols and len(res_display.columns) > 1:
                    y_cols = [res_display.columns[1]]
                if y_cols:
                    chart_path = plot_line(res_display, x_col, y_cols, title=desc, save_path=chart_dir / "trend.html")
        return desc, res, chart_path

    # ----- 销售分析：对比 -----
    if intent == "compare":
        group_col = params.get("group_column")
        value_col = params.get("value_column")
        year = params.get("year")
        # 无 group_column 时（如「2022年和2023年的销售额对比」被误解析为 compare），改用 yoy
        if not group_col and value_col:
            desc, res = yoy_analysis(df, schema, value_column=value_col)
        else:
            desc, res = compare_analysis(df, schema, group_col=group_col, value_col=value_col, year=year)
        if res.empty:
            return desc, res, None
        chart_path = None
        if chart_dir and len(res) > 0:
            x_col = res.columns[0]
            y_col = res.columns[1]
            chart_path = plot_bar(res, x_col, y_col, title=desc, save_path=chart_dir / "compare.html")
        return desc, res, chart_path

    # ----- 销售分析：异常检测 -----
    if intent == "anomaly":
        year = params.get("year")
        value_col = params.get("value_column")
        desc, res = anomaly_detection(df, schema, value_col=value_col, year=year)
        return desc, res, None

    # ----- 销售分析：最高/最低 -----
    if intent == "top_bottom":
        group_col = params.get("group_column")
        value_col = params.get("value_column")
        n = params.get("n", 5)
        top = "最高" in str(params.get("order", "最高")) or "top" in str(params.get("order", "")).lower()
        desc, res = top_bottom_analysis(df, schema, group_col=group_col, value_col=value_col, top=top, n=n)
        if res.empty:
            return desc, res, None
        chart_path = None
        if chart_dir and len(res) > 0:
            x_col, y_col = res.columns[0], res.columns[1]
            chart_path = plot_bar(res, x_col, y_col, title=desc, save_path=chart_dir / "top_bottom.html")
        return desc, res, chart_path

    # ----- 专业分析：帕累托 -----
    if intent == "pareto":
        gc = params.get("group_column")
        vc = params.get("value_column")
        desc, res = pareto_analysis(df, schema, group_col=gc, value_col=vc)
        if res.empty:
            return desc, res, None
        chart_path = plot_bar(res, res.columns[0], res.columns[1], title=desc, save_path=chart_dir / "pareto.html") if chart_dir and len(res) > 0 else None
        return desc, res, chart_path

    # ----- 专业分析：利润率 -----
    if intent == "profit_margin":
        gc = params.get("group_column")
        desc, res = profit_margin_analysis(df, schema, group_col=gc)
        if res.empty:
            return desc, res, None
        y_col = "利润率(%)" if "利润率(%)" in res.columns else res.columns[-1]
        chart_path = plot_bar(res, res.columns[0], y_col, title=desc, save_path=chart_dir / "profit_margin.html") if chart_dir and len(res) > 0 else None
        return desc, res, chart_path

    # ----- 专业分析：环比 -----
    if intent == "mom":
        vc = params.get("value_column")
        year = params.get("year")
        desc, res = mom_analysis(df, schema, value_col=vc, year=year)
        return desc, res, None

    # ----- 专业分析：相关性 -----
    if intent == "correlation":
        col1 = params.get("column") or params.get("col1")
        col2 = params.get("col2")
        desc, res = correlation_analysis(df, schema, col1=col1, col2=col2)
        return desc, res, None

    # ----- 专业分析：季节性分解 -----
    if intent == "seasonal":
        vc = params.get("value_column")
        year = params.get("year")
        desc, res = seasonal_decomposition(df, schema, value_col=vc, year=year)
        return desc, res, None

    # ----- 专业分析：数据质量报告 -----
    if intent == "data_quality":
        report = data_quality_report(df)
        lines = [f"总行数: {report['总行数']}", f"总列数: {report['总列数']}", f"重复行数: {report['重复行数']}"]
        if report.get("质量报告_采样说明"):
            lines.insert(0, report["质量报告_采样说明"])
        if report.get("缺失值"):
            for col, info in report["缺失值"].items():
                lines.append(f"  {col}: 缺失 {info['数量']} 条 ({info['占比(%)']}%)")
        return "数据质量报告：", "\n".join(lines), None

    # ----- 专业分析：显著性检验 -----
    if intent == "significance":
        gc = params.get("group_column")
        vc = params.get("value_column")
        desc, res = significance_test(df, schema, group_col=gc, value_col=vc)
        return desc, res, None

    # ----- 专业分析：简单预测 -----
    if intent == "forecast":
        vc = params.get("value_column")
        n = params.get("n", 3)
        desc, res = simple_forecast(df, schema, value_col=vc, periods=int(n))
        return desc, res, None

    # ----- 专业分析：变化归因 -----
    if intent == "attribution":
        vc = params.get("value_column")
        gc = params.get("group_column")
        year = params.get("year")
        desc, res = change_attribution(df, schema, value_col=vc, group_col=gc, year=year)
        return desc, res, None

    # ----- What-if 反事实 -----
    if intent == "what_if":
        region = params.get("region") or params.get("region_name")
        pct = params.get("pct_change") if params.get("pct_change") is not None else params.get("pct")
        if pct is None:
            pct = params.get("percent")
        try:
            pct_f = float(pct) if pct is not None else None
        except (TypeError, ValueError):
            pct_f = None
        region_col = params.get("region_column") or params.get("group_column")
        value_col = params.get("value_column")
        desc, res = what_if_regional_boost(
            df,
            schema,
            region_name=str(region or "").strip(),
            pct_change=float(pct_f if pct_f is not None else 0),
            region_col=region_col,
            value_col=value_col,
        )
        return desc, res, None

    # ----- 受限 Text-to-SQL（只读 SELECT） -----
    if intent == "nl_sql":
        sql = params.get("sql") or params.get("query")
        if not sql:
            return "请提供只读 SELECT 语句（参数 sql）。", None, None
        err, out = run_safe_sql_on_dataframe(str(sql).strip(), df, "t")
        if err:
            return err, None, None
        return "SQL 查询结果：", out, None

    # ----- 清洗 SQL（UPDATE / DELETE，写回当前表） -----
    if intent == "nl_sql_clean":
        sql = params.get("sql") or params.get("query")
        if not sql:
            return "请提供清洗 SQL：UPDATE t SET ... 或 DELETE FROM t WHERE ...（表名为 t）。", None, None
        err, out = run_cleaning_sql_on_dataframe(str(sql).strip(), df, "t")
        if err:
            return err, None, None
        r, c = out.shape
        tname = run_context.get("current_table_name") or "当前分析表"
        return (
            f"已应用清洗 SQL，写回内存表「{tname}」：共 {r} 行 × {c} 列（多表模式下仅更新当前表）。",
            out,
            None,
        )

    # ----- 当前表格导出（CSV / Excel） -----
    if intent == "export_table_csv":
        if not chart_dir:
            return "未配置输出目录。", None, None
        p = chart_dir / "export_table.csv"
        df.to_csv(p, index=False, encoding="utf-8-sig")
        return "已将当前加载的完整表格导出为 CSV（可用下载按钮保存）。", None, p

    if intent == "export_table_excel":
        if not chart_dir:
            return "未配置输出目录。", None, None
        p = chart_dir / "export_table.xlsx"
        try:
            df.to_excel(p, index=False)
        except Exception as e:
            return f"导出 Excel 失败：{e}", None, None
        return "已将当前加载的完整表格导出为 Excel（可用下载按钮保存）。", None, p

    # ----- 报告导出 -----
    if intent == "export_report":
        _, compare_res = compare_analysis(df, schema)
        _, trend_res = trend_analysis(df, schema)
        summary = _build_suggest_summary(df, schema)
        try:
            suggestion = generate_suggestions(summary)
        except Exception:
            suggestion = "（LLM 不可用时无法生成建议）"
        sections = [
            {"title": "对比分析", "content": compare_res if not compare_res.empty else "无数据"},
            {"title": "趋势分析", "content": trend_res if not trend_res.empty else "无数据"},
            {"title": "智能建议", "content": suggestion},
        ]
        out_path = (chart_dir / "analysis_report.html") if chart_dir else Path(".charts/analysis_report.html")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        _, path = export_report("销售数据分析报告", sections, output_path=out_path)
        return f"报告已导出至 {path}", str(path), path

    # ----- 智能建议 -----
    if intent == "suggest":
        summary = _build_suggest_summary(df, schema)
        suggestion = generate_suggestions(summary)
        return "智能建议：", suggestion, None

    return "未识别的操作，请换一种说法。", None, None


def _build_suggest_summary(df: pd.DataFrame, schema: Dict) -> str:
    """
    构建供智能建议使用的结构化摘要，含关键数值、占比、同比等，便于 LLM 引用具体数字。
    """
    parts = []
    # 地区/产品对比 + 占比
    _, compare_res = compare_analysis(df, schema)
    _, proportion_res = proportion_analysis(df, schema, group_column=None, value_column=None)
    if not compare_res.empty:
        cat_col = compare_res.columns[0]
        val_col = compare_res.columns[1]
        rows = []
        for _, row in compare_res.iterrows():
            try:
                v = float(row[val_col])
                rows.append(f"{row[cat_col]} {_format_num(v)}")
            except (TypeError, ValueError):
                pass
        if rows:
            parts.append("按地区/产品销售额对比：\n" + "；".join(rows))
    if not proportion_res.empty and "占比" in proportion_res.columns:
        cat_col = proportion_res.columns[0]
        val_col = proportion_res.columns[1]
        pct_col = proportion_res.columns[2]
        rows = []
        for _, row in proportion_res.iterrows():
            try:
                v = float(row[val_col])
                pct = row[pct_col]
                rows.append(f"{row[cat_col]} {_format_num(v)}，占比 {pct}")
            except (TypeError, ValueError):
                pass
        if rows:
            parts.append("各地区/产品占比：\n" + "；".join(rows))
    # 同比
    _, yoy_res = yoy_analysis(df, schema)
    if not yoy_res.empty and len(yoy_res) >= 2:
        rows = []
        for _, row in yoy_res.iterrows():
            year_col = yoy_res.columns[0]
            val_col = yoy_res.columns[1]
            yoy_col = yoy_res.columns[2] if len(yoy_res.columns) > 2 else None
            try:
                v = float(row[val_col])
                s = f"{row[year_col]}年 {_format_num(v)}"
                if yoy_col and row[yoy_col] != "-":
                    s += f"，同比 {row[yoy_col]}"
                rows.append(s)
            except (TypeError, ValueError):
                pass
        if rows:
            parts.append("同比变化：\n" + "；".join(rows))
    # 趋势
    _, trend_res = trend_analysis(df, schema)
    if not trend_res.empty:
        if "月份" in trend_res.columns:
            num_cols = [c for c in trend_res.columns if c != "月份" and pd.api.types.is_numeric_dtype(trend_res[c])]
            if num_cols:
                total = trend_res[num_cols].sum().sum()
                top_idx = trend_res[num_cols].sum(axis=1).idxmax()
                top_val = trend_res.loc[top_idx, "月份"] if "月份" in trend_res.columns else top_idx
                parts.append(f"趋势：最高月份 {top_val}，期间合计 {_format_num(float(total))}")
        else:
            parts.append("趋势：\n" + trend_res.head(12).to_string())
    # 原始表数值列聚合（便于建议引用总额、极值）
    num_raw = df.select_dtypes(include=["number"])
    if not num_raw.empty:
        agg_line = num_raw.agg(["sum", "mean", "max", "min"]).to_string()
        parts.append("全表数值列 sum/mean/max/min：\n" + agg_line)
    if not parts:
        parts.append("数据概览：\n" + df.head(20).to_string())
    return "\n\n".join(parts)

def _format_num(x: float) -> str:
    """将大数字格式化为易读形式（如 161万）。"""
    if abs(x) >= 10000:
        w = x / 10000
        return f"{int(w)}万" if abs(w - round(w)) < 1e-6 else f"{w:.1f}万"
    return f"{x:.1f}" if isinstance(x, float) else str(x)


def _extract_data_insights(result: Any, intent: str) -> str:
    """
    从分析结果中提取关键数据，生成可引用的文字摘要。
    便于在描述、建议中引用具体数字。
    """
    if not isinstance(result, pd.DataFrame) or result.empty:
        return ""
    parts = []
    num_cols = [c for c in result.columns if pd.api.types.is_numeric_dtype(result[c])]
    # 趋势表：多系列按月 → 指出合计最高的月份
    if intent == "trend" and "月份" in result.columns and num_cols:
        tcols = [c for c in num_cols if c in result.columns]
        if tcols:
            row_sum = result[tcols].sum(axis=1)
            imax = row_sum.idxmax()
            best_month = result.loc[imax, "月份"]
            parts.append(
                f"关键数据：数值列按月汇总之和最高的月份为 {best_month}（合计 {_format_num(float(row_sum.loc[imax]))}）"
            )
            return parts[0]
    # 利润率分析：优先展示利润率列
    if intent == "profit_margin" and "利润率(%)" in result.columns:
        rows = [f"{result.iloc[i][result.columns[0]]} {result.iloc[i]['利润率(%)']}%" for i in range(min(5, len(result)))]
        if rows:
            return "关键数据：" + "；".join(rows)

    # 异常检测结果：月份、检测方式、数值（数值可能为字符串如 -35.9%）
    if intent == "anomaly" and len(result) > 0 and "月份" in result.columns:
        rows = []
        for i in range(min(5, len(result))):
            m = result.iloc[i].get("月份", result.iloc[i, 0])
            way = result.iloc[i].get("检测方式", "")
            val = result.iloc[i].get("数值", result.iloc[i, -1] if len(result.columns) > 1 else "")
            rows.append(f"{m} {way} {val}")
        if rows:
            return "关键数据：" + "；".join(rows)

    if not num_cols:
        return ""
    try:
        # 两列结构：类别列 + 数值列（如 地区, 销售额）
        if len(result.columns) >= 2 and result.shape[0] > 0:
            cat_col = result.columns[0]
            val_col = num_cols[0] if num_cols[0] in result.columns else result.columns[-1]
            rows = []
            for i in range(min(5, len(result))):
                cat_val = result.iloc[i][cat_col]
                num_val = result.iloc[i][val_col]
                try:
                    n = float(num_val)
                    if not pd.isna(n):
                        rows.append(f"{cat_val} {_format_num(n)}")
                except (TypeError, ValueError):
                    pass
            if rows:
                parts.append("关键数据：" + "；".join(rows))
        # 透视表/趋势表：多列数值
        elif len(num_cols) > 1:
            total = result[num_cols].sum().sum()
            parts.append(f"关键数据：期间合计 {_format_num(float(total))}")
        elif len(num_cols) == 1 and len(result) > 0:
            val_col = num_cols[0]
            total = result[val_col].sum()
            idx_col = result.columns[0] if result.columns[0] != val_col else result.index.name
            if idx_col and idx_col in result.columns:
                top_row = result.loc[result[val_col].idxmax()]
                parts.append(f"关键数据：最高 {top_row[idx_col]} {_format_num(float(top_row[val_col]))}，合计 {_format_num(float(total))}")
            else:
                parts.append(f"关键数据：合计 {_format_num(float(total))}")
    except Exception:
        pass
    return "\n".join(parts) if parts else ""


def format_result(result: Any) -> str:
    """将执行结果格式化为可读字符串."""
    if result is None:
        return ""
    if isinstance(result, pd.DataFrame):
        df_show = result.head(50)
        text = df_show.to_string(max_rows=50, max_cols=20)
        if len(result) > 50:
            text += f"\n...（仅显示前 50 行，共 {len(result)} 行）"
        return text
    if isinstance(result, list):
        return ", ".join(str(x) for x in result)
    if isinstance(result, dict):
        return "\n".join(f"  {k}: {v}" for k, v in result.items())
    return str(result)
