# -*- coding: utf-8 -*-
"""
数据分析模块：销售数据统计、趋势、对比、异常检测。
对应开题任务书：实现销售数据的自动化分析与可视化展示。
"""

from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from .table_profile import (
    get_date_col as _get_date_col,
    get_product_col as _get_product_col,
    get_region_col as _get_region_col,
    get_value_col as _get_value_col,
)


def trend_analysis(
    df: pd.DataFrame,
    schema: Dict,
    year: Optional[int] = None,
    group_col: Optional[str] = None,
    value_col: Optional[str] = None,
) -> Tuple[str, pd.DataFrame]:
    """
    趋势分析：按时间（月）汇总销售额/利润变化。
    若指定 group_col（如地区），则按地区分别展示趋势。
    """
    date_col = _get_date_col(df, schema) or group_col
    if date_col is None:
        for c in df.columns:
            if pd.api.types.is_datetime64_any_dtype(df[c]):
                date_col = c
                break
    if date_col is None:
        return "表中无日期列，无法做趋势分析。", pd.DataFrame()

    value_col = value_col or _get_value_col(df, schema)
    if value_col is None:
        return "表中无数值列，无法做趋势分析。", pd.DataFrame()

    work = df.copy()
    work[date_col] = pd.to_datetime(work[date_col], errors="coerce")
    work = work.dropna(subset=[date_col])

    if year:
        work = work[work[date_col].dt.year == year]
    work["_month"] = work[date_col].dt.to_period("M")

    if group_col and group_col in work.columns:
        if value_col not in work.columns or not pd.api.types.is_numeric_dtype(work[value_col]):
            value_col = _get_value_col(df, schema)
        if value_col is None or value_col not in work.columns or not pd.api.types.is_numeric_dtype(work[value_col]):
            return "无数值列可供汇总。", pd.DataFrame()
        agg = work.groupby(["_month", group_col])[value_col].sum().reset_index()
        agg = agg.pivot(index="_month", columns=group_col, values=value_col).fillna(0)
        agg = agg.reset_index().rename(columns={"_month": "月份"})
        desc = f"{year or '全部'}年按{group_col}的{value_col}趋势（按月）："
    else:
        if value_col not in work.columns or not pd.api.types.is_numeric_dtype(work[value_col]):
            value_col = _get_value_col(df, schema)
        if value_col is None or value_col not in work.columns or not pd.api.types.is_numeric_dtype(work[value_col]):
            return "无数值列可供汇总。", pd.DataFrame()
        agg = work.groupby("_month")[value_col].sum().reset_index()
        agg.columns = ["月份", value_col]
        desc = f"{year or '全部'}年{value_col}趋势（按月）："
    if not agg.empty and "月份" in agg.columns:
        agg = agg.copy()
        agg["月份"] = agg["月份"].astype(str)
    return desc, agg


def compare_analysis(
    df: pd.DataFrame,
    schema: Dict,
    group_col: Optional[str] = None,
    value_col: Optional[str] = None,
    agg_func: str = "sum",
    year: Optional[int] = None,
) -> Tuple[str, pd.DataFrame]:
    """对比分析：按地区/产品汇总销售额或利润。支持按年份筛选。"""
    group_col = group_col or _get_region_col(df, schema) or _get_product_col(df, schema)
    value_col = value_col or _get_value_col(df, schema)
    if not group_col or group_col not in df.columns:
        return "请指定分组列（如地区、产品类别）。", pd.DataFrame()
    if not value_col or value_col not in df.columns:
        return "请指定数值列（如销售额、利润）。", pd.DataFrame()

    work = df.copy()
    if year:
        date_col = _get_date_col(df, schema)
        if date_col and date_col in work.columns:
            work[date_col] = pd.to_datetime(work[date_col], errors="coerce")
            work = work[work[date_col].dt.year == year]

    g = work.groupby(group_col, dropna=False)[value_col]
    if agg_func == "mean":
        res = g.mean().reset_index()
    else:
        res = g.sum().reset_index()
    res.columns = [group_col, f"{value_col}({agg_func})"]
    return f"{year or '全部'}年按{group_col}的{value_col}对比：" if year else f"按{group_col}的{value_col}对比：", res


def anomaly_detection(
    df: pd.DataFrame,
    schema: Dict,
    value_col: Optional[str] = None,
    year: Optional[int] = None,
    threshold_pct: float = 0.15,
    method: str = "综合",
) -> Tuple[str, pd.DataFrame]:
    """
    异常检测：找出销售额明显下降的月份。
    支持两种方法：
    - 环比：环比下降超过 threshold_pct 的月份
    - 统计：Z-score < -1.5 的月份（相对历史均值偏低）
    - 综合：合并两种方法的检测结果
    """
    date_col = _get_date_col(df, schema)
    value_col = value_col or _get_value_col(df, schema)
    if not date_col or not value_col:
        return "需要日期列和数值列。", pd.DataFrame()

    work = df.copy()
    work[date_col] = pd.to_datetime(work[date_col], errors="coerce")
    work = work.dropna(subset=[date_col, value_col])
    if year:
        work = work[work[date_col].dt.year == year]
    work["_month"] = work[date_col].dt.to_period("M")
    monthly = work.groupby("_month")[value_col].sum().sort_index()

    if len(monthly) < 2:
        return "数据不足，无法计算环比。", pd.DataFrame()

    rows = []
    desc_parts = []

    # 方法1：环比下降
    if method in ("环比", "综合"):
        change = monthly.pct_change()
        drops = change[change < -threshold_pct].dropna()
        for m, pct in drops.items():
            rows.append({"月份": str(m), "检测方式": "环比下降", "数值": f"{pct*100:.1f}%"})
        if not drops.empty:
            desc_parts.append(f"环比降幅>{threshold_pct*100:.0f}%")

    # 方法2：Z-score 统计异常（低于均值 1.5 个标准差以上）
    if method in ("统计", "综合") and len(monthly) >= 3:
        mean_val = monthly.mean()
        std_val = monthly.std()
        if std_val and std_val > 0:
            z_scores = (monthly - mean_val) / std_val
            lows = z_scores[z_scores < -1.5]
            for m in lows.index:
                if not any(r.get("月份") == str(m) for r in rows):
                    rows.append({
                        "月份": str(m),
                        "检测方式": "统计偏低",
                        "数值": f"Z={z_scores[m]:.2f}",
                    })
            if not lows.empty:
                desc_parts.append("Z-score<-1.5")

    if not rows:
        return f"未发现{value_col}明显异常的月份。", pd.DataFrame()

    res = pd.DataFrame(rows)
    desc = f"以下月份{value_col}出现异常（{'; '.join(desc_parts)}）："
    return desc, res


def top_bottom_analysis(
    df: pd.DataFrame,
    schema: Dict,
    group_col: Optional[str] = None,
    value_col: Optional[str] = None,
    top: bool = True,
    n: int = 5,
) -> Tuple[str, pd.DataFrame]:
    """找出利润/销售额最高或最低的产品/地区。"""
    group_col = group_col or _get_product_col(df, schema) or _get_region_col(df, schema)
    value_col = value_col or _get_value_col(df, schema, prefer="利润") or _get_value_col(df, schema)
    if not group_col or not value_col:
        return "请指定分组列和数值列。", pd.DataFrame()

    agg = df.groupby(group_col, dropna=False)[value_col].sum().reset_index()
    agg = agg.sort_values(value_col, ascending=not top).head(n)
    direction = "最高" if top else "最低"
    return f"{value_col}{direction}的{group_col}（Top{n}）：", agg


def filter_by_year_region(
    df: pd.DataFrame,
    schema: Dict,
    year: Optional[int] = None,
    region: Optional[str] = None,
) -> pd.DataFrame:
    """按年份、地区筛选。"""
    work = df.copy()
    date_col = _get_date_col(df, schema)
    region_col = _get_region_col(df, schema)

    if year and date_col and date_col in work.columns:
        work[date_col] = pd.to_datetime(work[date_col], errors="coerce")
        work = work[work[date_col].dt.year == year]
    if region and region_col and region_col in work.columns:
        work = work[work[region_col].astype(str).str.contains(str(region), na=False)]
    return work


def query_content(
    df: pd.DataFrame,
    schema: Dict,
    region: Optional[str] = None,
    product: Optional[str] = None,
    year: Optional[int] = None,
    value_col: Optional[str] = None,
    value_min: Optional[float] = None,
    value_max: Optional[float] = None,
) -> Tuple[str, pd.DataFrame]:
    """
    按条件查询表格内容：地区、产品、年份、数值范围。
    例如：华东地区的数据、电子产品的销售、销售额大于10万的记录。
    """
    work = df.copy()
    date_col = _get_date_col(df, schema)
    region_col = _get_region_col(df, schema)
    product_col = _get_product_col(df, schema)

    if year and date_col and date_col in work.columns:
        work[date_col] = pd.to_datetime(work[date_col], errors="coerce")
        work = work[work[date_col].dt.year == year]

    if region and region_col and region_col in work.columns:
        work = work[work[region_col].astype(str).str.strip() == str(region).strip()]

    if product and product_col and product_col in work.columns:
        work = work[work[product_col].astype(str).str.contains(str(product), na=False)]

    if value_col and value_col in work.columns and pd.api.types.is_numeric_dtype(work[value_col]):
        if value_min is not None:
            work = work[work[value_col] >= value_min]
        if value_max is not None:
            work = work[work[value_col] <= value_max]

    conds = [s for s in [
        region and f"地区=「{region}」", product and f"产品含「{product}」", year and f"{year}年",
        value_col and value_min is not None and f"{value_col}≥{value_min}",
        value_col and value_max is not None and f"{value_col}≤{value_max}",
    ] if s]
    if region and len(work) == 0:
        desc = f"未找到「{region}」地区的数据，该地区可能不在数据中。"
    elif conds:
        desc = "查询结果（" + "，".join(conds) + f"），共 {len(work)} 条："
    else:
        desc = f"查询结果，共 {len(work)} 条："
    return desc, work


def sort_data(
    df: pd.DataFrame,
    schema: Dict,
    sort_column: Optional[str] = None,
    ascending: bool = False,
    n: Optional[int] = None,
) -> Tuple[str, pd.DataFrame]:
    """按某列排序，支持取前 n 条。"""
    sort_column = sort_column or _get_value_col(df, schema)
    if not sort_column or sort_column not in df.columns:
        return "请指定排序列。", pd.DataFrame()
    if not pd.api.types.is_numeric_dtype(df[sort_column]):
        return "排序列需为数值型。", pd.DataFrame()
    res = df.sort_values(sort_column, ascending=ascending)
    if n:
        res = res.head(n)
    direction = "升序" if ascending else "降序"
    return f"按「{sort_column}」{direction}排序" + (f"（前{n}条）" if n else "") + "：", res


def unique_values(
    df: pd.DataFrame,
    schema: Dict,
    column: Optional[str] = None,
) -> Tuple[str, Any]:
    """某列有哪些不同的值。"""
    column = column or _get_region_col(df, schema) or _get_product_col(df, schema)
    if not column or column not in df.columns:
        return "请指定列名。", None
    vals = df[column].dropna().unique().tolist()
    return f"「{column}」共有 {len(vals)} 个不同值：", vals


def proportion_analysis(
    df: pd.DataFrame,
    schema: Dict,
    group_column: Optional[str] = None,
    value_column: Optional[str] = None,
) -> Tuple[str, pd.DataFrame]:
    """占比分析：各地区/产品占总销售额的百分比。"""
    group_column = group_column or _get_region_col(df, schema) or _get_product_col(df, schema)
    value_column = value_column or _get_value_col(df, schema)
    if not group_column or not value_column:
        return "请指定分组列和数值列。", pd.DataFrame()
    agg = df.groupby(group_column, dropna=False)[value_column].sum().reset_index()
    total = agg[value_column].sum()
    agg["占比"] = (agg[value_column] / total * 100).round(2).astype(str) + "%"
    agg.columns = [group_column, value_column, "占比"]
    return f"各{group_column}的{value_column}占比：", agg


def max_min_analysis(
    df: pd.DataFrame,
    schema: Dict,
    column: Optional[str] = None,
) -> Tuple[str, Dict]:
    """某列的最大值、最小值。"""
    column = column or _get_value_col(df, schema)
    if not column or column not in df.columns or not pd.api.types.is_numeric_dtype(df[column]):
        return "请指定数值列。", {}
    return f"「{column}」：", {"最大值": df[column].max(), "最小值": df[column].min()}


def pivot_analysis(
    df: pd.DataFrame,
    schema: Dict,
    index_col: Optional[str] = None,
    columns_col: Optional[str] = None,
    value_col: Optional[str] = None,
) -> Tuple[str, pd.DataFrame]:
    """交叉透视：如地区×产品的销售额汇总。"""
    index_col = index_col or _get_region_col(df, schema)
    columns_col = columns_col or _get_product_col(df, schema)
    value_col = value_col or _get_value_col(df, schema)
    if not index_col or not columns_col or not value_col:
        return "需要行维度、列维度和数值列（如地区、产品、销售额）。", pd.DataFrame()
    res = df.pivot_table(index=index_col, columns=columns_col, values=value_col, aggfunc="sum", fill_value=0)
    return f"{index_col}×{columns_col} 的{value_col}汇总：", res


def median_analysis(
    df: pd.DataFrame,
    schema: Dict,
    column: Optional[str] = None,
) -> Tuple[str, float]:
    """某列的中位数。"""
    column = column or _get_value_col(df, schema)
    if not column or column not in df.columns or not pd.api.types.is_numeric_dtype(df[column]):
        return "请指定数值列。", 0.0
    return f"「{column}」的中位数：", float(df[column].median())


def yoy_analysis(
    df: pd.DataFrame,
    schema: Dict,
    value_column: Optional[str] = None,
) -> Tuple[str, pd.DataFrame]:
    """同比增长：按年对比销售额/利润变化。"""
    date_col = _get_date_col(df, schema)
    value_column = value_column or _get_value_col(df, schema)
    if not date_col or not value_column:
        return "需要日期列和数值列。", pd.DataFrame()
    work = df.copy()
    work[date_col] = pd.to_datetime(work[date_col], errors="coerce")
    work = work.dropna(subset=[date_col, value_column])
    work["_year"] = work[date_col].dt.year
    yearly = work.groupby("_year")[value_column].sum().sort_index()
    if len(yearly) < 2:
        return "数据不足两年，无法计算同比。", pd.DataFrame()
    yoy = yearly.pct_change() * 100
    res = pd.DataFrame({"年份": yearly.index, value_column: yearly.values, "同比增长(%)": yoy.values})
    res["同比增长(%)"] = res["同比增长(%)"].apply(lambda x: f"{x:.1f}%" if pd.notna(x) else "-")
    return f"{value_column}同比变化：", res


# ========== 专业分析扩展 ==========

def pareto_analysis(
    df: pd.DataFrame,
    schema: Dict,
    group_col: Optional[str] = None,
    value_col: Optional[str] = None,
    threshold: float = 0.8,
) -> Tuple[str, pd.DataFrame]:
    """帕累托分析（80/20）：找出贡献 threshold 占比的类别。"""
    group_col = group_col or _get_region_col(df, schema) or _get_product_col(df, schema)
    value_col = value_col or _get_value_col(df, schema)
    if not group_col or not value_col:
        return "请指定分组列和数值列。", pd.DataFrame()
    agg = df.groupby(group_col, dropna=False)[value_col].sum().reset_index()
    agg = agg.sort_values(value_col, ascending=False).reset_index(drop=True)
    total = agg[value_col].sum()
    agg["累计占比"] = agg[value_col].cumsum() / total
    # 取累计达到 threshold 所需的最少类别（包含「把累计推到≥80%」的那一行）
    prev_cum = agg["累计占比"].shift(1, fill_value=0)
    cutoff = agg[prev_cum < threshold]
    if cutoff.empty:
        cutoff = agg.head(1)
    cutoff = cutoff.copy()
    cutoff["累计占比"] = (cutoff["累计占比"] * 100).round(1).astype(str) + "%"
    return f"帕累托分析：贡献{threshold*100:.0f}%的{group_col}（共{len(cutoff)}项）：", cutoff


def profit_margin_analysis(
    df: pd.DataFrame,
    schema: Dict,
    group_col: Optional[str] = None,
) -> Tuple[str, pd.DataFrame]:
    """利润率分析：按产品/地区计算利润率（利润/销售额）。"""
    sales_col = _get_value_col(df, schema, prefer="销售额")
    profit_col = _get_value_col(df, schema, prefer="利润")
    if not sales_col or not profit_col or sales_col == profit_col:
        for c in df.columns:
            if "利润" in str(c) and c != sales_col:
                profit_col = c
                break
    if not sales_col or not profit_col or sales_col not in df.columns or profit_col not in df.columns:
        return "需要销售额和利润两列。", pd.DataFrame()
    group_col = group_col or _get_product_col(df, schema) or _get_region_col(df, schema)
    if not group_col or group_col not in df.columns:
        return "请指定分组列（如产品类别、地区）。", pd.DataFrame()
    agg = df.groupby(group_col, dropna=False).agg({sales_col: "sum", profit_col: "sum"}).reset_index()
    agg["利润率(%)"] = (agg[profit_col] / agg[sales_col] * 100).round(2)
    agg = agg.sort_values("利润率(%)", ascending=False)
    return f"各{group_col}的利润率（利润/销售额）：", agg


def mom_analysis(
    df: pd.DataFrame,
    schema: Dict,
    value_col: Optional[str] = None,
    year: Optional[int] = None,
) -> Tuple[str, pd.DataFrame]:
    """环比增长率：按月对比变化。"""
    date_col = _get_date_col(df, schema)
    value_col = value_col or _get_value_col(df, schema)
    if not date_col or not value_col:
        return "需要日期列和数值列。", pd.DataFrame()
    work = df.copy()
    work[date_col] = pd.to_datetime(work[date_col], errors="coerce")
    work = work.dropna(subset=[date_col, value_col])
    if year:
        work = work[work[date_col].dt.year == year]
    work["_month"] = work[date_col].dt.to_period("M")
    monthly = work.groupby("_month")[value_col].sum().sort_index()
    if len(monthly) < 2:
        return "数据不足，无法计算环比。", pd.DataFrame()
    mom = monthly.pct_change() * 100
    res = pd.DataFrame({"月份": monthly.index.astype(str), value_col: monthly.values, "环比(%)": mom.values})
    res["环比(%)"] = res["环比(%)"].apply(lambda x: f"{x:.1f}%" if pd.notna(x) else "-")
    return f"{value_col}环比变化" + (f"（{year}年）" if year else "") + "：", res


def correlation_analysis(
    df: pd.DataFrame,
    schema: Dict,
    col1: Optional[str] = None,
    col2: Optional[str] = None,
) -> Tuple[str, Any]:
    """相关性分析：两列 Pearson 相关，或全表数值列相关矩阵。"""
    num_cols = [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c])]
    if not num_cols:
        return "表中无数值列。", None
    if col1 and col2 and col1 in df.columns and col2 in df.columns:
        if not pd.api.types.is_numeric_dtype(df[col1]) or not pd.api.types.is_numeric_dtype(df[col2]):
            return "两列需为数值型。", None
        r = df[[col1, col2]].corr().iloc[0, 1]
        return f"「{col1}」与「{col2}」的 Pearson 相关系数：{r:.4f}", {"相关系数": r, "col1": col1, "col2": col2}
    corr = df[num_cols].corr()
    return "数值列相关矩阵：", corr


def seasonal_decomposition(
    df: pd.DataFrame,
    schema: Dict,
    value_col: Optional[str] = None,
    year: Optional[int] = None,
) -> Tuple[str, pd.DataFrame]:
    """季节性分解：趋势、季节、残差。"""
    try:
        from statsmodels.tsa.seasonal import seasonal_decompose
    except ImportError:
        return "需要安装 statsmodels：pip install statsmodels", pd.DataFrame()
    date_col = _get_date_col(df, schema)
    value_col = value_col or _get_value_col(df, schema)
    if not date_col or not value_col:
        return "需要日期列和数值列。", pd.DataFrame()
    work = df.copy()
    work[date_col] = pd.to_datetime(work[date_col], errors="coerce")
    work = work.dropna(subset=[date_col, value_col])
    work["_month"] = work[date_col].dt.to_period("M")
    monthly = work.groupby("_month")[value_col].sum().sort_index()
    if year:
        monthly = monthly[monthly.index.astype(str).str.startswith(str(year))]
    if len(monthly) < 12:
        return "至少需要12个月数据。", pd.DataFrame()
    # seasonal_decompose 需要至少 2 个完整周期（24 期）
    if len(monthly) < 24:
        period = 6
        hint = "（数据不足24月，采用半年周期）"
    else:
        period = 12
        hint = ""
    monthly.index = monthly.index.to_timestamp()
    decomp = seasonal_decompose(monthly, model="additive", period=period, extrapolate_trend="freq")
    trend_vals = decomp.trend.values
    seasonal_vals = decomp.seasonal.values
    resid_vals = decomp.resid.values
    res = pd.DataFrame({
        "月份": monthly.index.strftime("%Y-%m"),
        "原始值": monthly.values.astype(int),
        "趋势": np.round(trend_vals, 0),
        "季节性": np.round(seasonal_vals, 0),
        "残差": np.round(resid_vals, 0),
    })
    return f"{value_col}季节性分解（加法模型）{hint}：", res


def significance_test(
    df: pd.DataFrame,
    schema: Dict,
    group_col: Optional[str] = None,
    value_col: Optional[str] = None,
) -> Tuple[str, Dict]:
    """显著性检验：各地区/产品间均值差异（ANOVA 或 t 检验）。"""
    try:
        from scipy import stats
    except ImportError:
        return "需要安装 scipy：pip install scipy", {}
    group_col = group_col or _get_region_col(df, schema) or _get_product_col(df, schema)
    value_col = value_col or _get_value_col(df, schema)
    if not group_col or not value_col:
        return "请指定分组列和数值列。", {}
    groups = [g[value_col].dropna().values for _, g in df.groupby(group_col) if len(g) >= 2]
    if len(groups) < 2:
        return "分组数不足，无法检验。", {}
    if len(groups) == 2:
        stat, p = stats.ttest_ind(groups[0], groups[1])
        return f"t 检验（{group_col}两组）：t={stat:.4f}, p={p:.4f}" + ("，差异显著(p<0.05)" if p < 0.05 else "，差异不显著"), {"statistic": stat, "pvalue": p}
    stat, p = stats.f_oneway(*groups)
    return f"ANOVA（{group_col}多组）：F={stat:.4f}, p={p:.4f}" + ("，差异显著(p<0.05)" if p < 0.05 else "，差异不显著"), {"statistic": stat, "pvalue": p}


def simple_forecast(
    df: pd.DataFrame,
    schema: Dict,
    value_col: Optional[str] = None,
    periods: int = 3,
) -> Tuple[str, pd.DataFrame]:
    """简单预测：基于线性趋势预测未来 periods 期。"""
    date_col = _get_date_col(df, schema)
    value_col = value_col or _get_value_col(df, schema)
    if not date_col or not value_col:
        return "需要日期列和数值列。", pd.DataFrame()
    work = df.copy()
    work[date_col] = pd.to_datetime(work[date_col], errors="coerce")
    work = work.dropna(subset=[date_col, value_col])
    work["_month"] = work[date_col].dt.to_period("M")
    monthly = work.groupby("_month")[value_col].sum().sort_index()
    if len(monthly) < 6:
        return "至少需要6期数据。", pd.DataFrame()
    x = np.arange(len(monthly))
    y = monthly.values
    slope = np.polyfit(x, y, 1)[0]
    last_val = monthly.iloc[-1]
    last_idx = len(monthly) - 1
    preds = []
    for i in range(1, periods + 1):
        pred = last_val + slope * i
        preds.append({"期数": f"+{i}", "预测值": round(pred, 2)})
    res = pd.DataFrame(preds)
    return f"{value_col}未来{periods}期预测（线性趋势）：", res


def change_attribution(
    df: pd.DataFrame,
    schema: Dict,
    value_col: Optional[str] = None,
    group_col: Optional[str] = None,
    year: Optional[int] = None,
) -> Tuple[str, pd.DataFrame]:
    """变化归因：分析销售额变化的主要贡献因素（地区/产品贡献度变化）。"""
    group_col = group_col or _get_region_col(df, schema) or _get_product_col(df, schema)
    value_col = value_col or _get_value_col(df, schema)
    date_col = _get_date_col(df, schema)
    if not group_col or not value_col or not date_col:
        return "需要日期列、分组列和数值列。", pd.DataFrame()
    work = df.copy()
    work[date_col] = pd.to_datetime(work[date_col], errors="coerce")
    work = work.dropna(subset=[date_col, value_col, group_col])
    work["_period"] = work[date_col].dt.to_period("M")
    if year:
        work = work[work[date_col].dt.year == year]
    pivot = work.pivot_table(index="_period", columns=group_col, values=value_col, aggfunc="sum", fill_value=0)
    if len(pivot) < 2:
        return "数据不足两期。", pd.DataFrame()
    total_prev = pivot.iloc[-2].sum()
    if total_prev == 0:
        return "上一期合计为0，无法计算归因。", pd.DataFrame()
    total_change = (pivot.iloc[-1].sum() - total_prev) / total_prev * 100
    contrib = (pivot.iloc[-1] - pivot.iloc[-2]) / total_prev * 100
    contrib = contrib.sort_values(ascending=False)
    res = pd.DataFrame({group_col: contrib.index, "贡献度变化(%)": contrib.values.round(2)})
    return f"变化归因：总变化{total_change:.1f}%，各{group_col}贡献度：", res


def what_if_regional_boost(
    df: pd.DataFrame,
    schema: Dict,
    region_name: str,
    pct_change: float,
    region_col: Optional[str] = None,
    value_col: Optional[str] = None,
) -> Tuple[str, pd.DataFrame]:
    """
    What-if：假设某地区数值列整体提高/降低 pct_change% 后，总合计的变化。
    pct_change 为正表示提高，为负表示降低。
    """
    region_col = region_col or _get_region_col(df, schema)
    value_col = value_col or _get_value_col(df, schema)
    if not region_col or not value_col:
        return "需要地区列与数值列（如销售额）。", pd.DataFrame()
    if value_col not in df.columns or region_col not in df.columns:
        return "列不存在。", pd.DataFrame()
    if not region_name or not str(region_name).strip():
        return "请指定地区名称。", pd.DataFrame()
    work = df.copy()
    work[value_col] = pd.to_numeric(work[value_col], errors="coerce")
    work = work.dropna(subset=[value_col, region_col])
    total_before = float(work[value_col].sum())
    mask = work[region_col].astype(str).str.strip() == str(region_name).strip()
    if not mask.any():
        avail = work[region_col].astype(str).unique()[:20]
        return f"未找到地区「{region_name}」。可选示例：{', '.join(map(str, avail))}", pd.DataFrame()
    sub_before = float(work.loc[mask, value_col].sum())
    factor = 1.0 + float(pct_change) / 100.0
    total_after = total_before - sub_before + sub_before * factor
    delta = total_after - total_before
    pct_total = (delta / total_before * 100) if total_before else 0.0
    res = pd.DataFrame(
        [
            {"指标": "调整前总" + value_col, "数值": round(total_before, 2)},
            {"指标": f"该地区原{value_col}", "数值": round(sub_before, 2)},
            {"指标": "假设该地区变化(%)", "数值": round(pct_change, 2)},
            {"指标": "调整后总" + value_col, "数值": round(total_after, 2)},
            {"指标": "总变化额", "数值": round(delta, 2)},
            {"指标": "总变化占原总额(%)", "数值": round(pct_total, 2)},
        ]
    )
    desc = (
        f"What-if：若「{region_name}」的{value_col}整体变化 {pct_change:+.1f}%，"
        f"则总{value_col}由 {total_before:,.2f} 变为 {total_after:,.2f}（变化 {delta:+,.2f}）。"
    )
    return desc, res
