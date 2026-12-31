# -*- coding: utf-8 -*-
"""
可视化模块：柱状图、折线图，直观呈现趋势与对比关系。
对应开题任务书：自动绘制柱状图、折线图等可视化图表。
"""

import os
import tempfile
from pathlib import Path
from typing import Optional, Union

import pandas as pd

# 优先使用 plotly（可交互），fallback 到 matplotlib
try:
    import plotly.express as px
    import plotly.graph_objects as go
    HAS_PLOTLY = True
except ImportError:
    HAS_PLOTLY = False

try:
    # 受限环境（如 CI / 沙箱）下，用户家目录可能不可写，先兜底缓存目录。
    if not os.environ.get("MPLCONFIGDIR"):
        mpl_dir = Path(tempfile.gettempdir()) / "tabular_agent_mplconfig"
        mpl_dir.mkdir(parents=True, exist_ok=True)
        os.environ["MPLCONFIGDIR"] = str(mpl_dir)
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    HAS_MPL = True
except ImportError:
    HAS_MPL = False


def plot_bar(
    df: pd.DataFrame,
    x_col: str,
    y_col: str,
    title: str = "柱状图",
    save_path: Optional[Union[str, Path]] = None,
) -> Optional[Path]:
    """绘制柱状图，用于对比不同类别。"""
    if df.empty or x_col not in df.columns or y_col not in df.columns:
        return None

    if HAS_PLOTLY:
        fig = px.bar(df, x=x_col, y=y_col, title=title)
        if save_path:
            p = Path(save_path)
            p.parent.mkdir(parents=True, exist_ok=True)
            fig.write_html(str(p.with_suffix(".html")))
            return p.with_suffix(".html")
        return None

    if HAS_MPL:
        fig, ax = plt.subplots(figsize=(10, 5))
        ax.bar(df[x_col].astype(str), df[y_col])
        ax.set_title(title)
        ax.set_xlabel(x_col)
        ax.set_ylabel(y_col)
        plt.xticks(rotation=45, ha="right")
        plt.tight_layout()
        if save_path:
            p = Path(save_path)
            p = p.with_suffix(".png") if p.suffix == ".html" else p
            p.parent.mkdir(parents=True, exist_ok=True)
            plt.savefig(p, dpi=150)
            plt.close()
            return p
        plt.close()
    return None


def plot_line(
    df: pd.DataFrame,
    x_col: str,
    y_cols: Optional[list] = None,
    title: str = "折线图",
    save_path: Optional[Union[str, Path]] = None,
) -> Optional[Path]:
    """
    绘制折线图，用于趋势分析。
    y_cols: 若为多列，则绘制多条线（如多地区趋势）。
    """
    if df.empty:
        return None

    # 若 df 是 pivot 后的（index=月份，columns=地区），则多列
    if y_cols is None:
        numeric = df.select_dtypes(include="number").columns.tolist()
        y_cols = numeric if numeric else [df.columns[1]] if len(df.columns) > 1 else []
    if not y_cols:
        return None

    x_vals = df.index if x_col not in df.columns else df[x_col]
    x_vals = [str(x) for x in x_vals]

    if HAS_PLOTLY:
        fig = go.Figure()
        for col in y_cols:
            if col in df.columns:
                fig.add_trace(go.Scatter(x=x_vals, y=df[col], mode="lines+markers", name=col))
            elif hasattr(df, "columns") and col in df.columns:
                fig.add_trace(go.Scatter(x=x_vals, y=df[col], mode="lines+markers", name=col))
        fig.update_layout(title=title, xaxis_title=x_col or "时间", yaxis_title="数值")
        if save_path:
            p = Path(save_path)
            p.parent.mkdir(parents=True, exist_ok=True)
            fig.write_html(str(p.with_suffix(".html")))
            return p.with_suffix(".html")
        return None

    if HAS_MPL:
        fig, ax = plt.subplots(figsize=(10, 5))
        for col in y_cols:
            if col in df.columns:
                ax.plot(x_vals, df[col], marker="o", label=col)
        ax.set_title(title)
        ax.set_xlabel(x_col or "时间")
        ax.legend()
        plt.xticks(rotation=45, ha="right")
        plt.tight_layout()
        if save_path:
            p = Path(save_path)
            p = p.with_suffix(".png") if p.suffix == ".html" else p
            p.parent.mkdir(parents=True, exist_ok=True)
            plt.savefig(p, dpi=150)
            plt.close()
            return p
        plt.close()
    return None


def plot_trend_multi(
    df: pd.DataFrame,
    title: str = "趋势图",
    save_path: Optional[Union[str, Path]] = None,
) -> Optional[Path]:
    """
    多系列折线图：df 的 index 为时间，columns 为不同系列（如地区）。
    """
    if df.empty or len(df.columns) == 0:
        return None

    x_vals = [str(i) for i in df.index]
    if HAS_PLOTLY:
        fig = go.Figure()
        for col in df.columns:
            fig.add_trace(go.Scatter(x=x_vals, y=df[col], mode="lines+markers", name=str(col)))
        fig.update_layout(title=title, xaxis_title="时间", yaxis_title="数值")
        if save_path:
            p = Path(save_path)
            p.parent.mkdir(parents=True, exist_ok=True)
            fig.write_html(str(p.with_suffix(".html")))
            return p.with_suffix(".html")
    return None


def plot_pie(
    df: pd.DataFrame,
    names_col: str,
    values_col: str,
    title: str = "占比图",
    save_path: Optional[Union[str, Path]] = None,
) -> Optional[Path]:
    """饼图：类别占比。"""
    if df.empty or names_col not in df.columns or values_col not in df.columns:
        return None
    sub = df[[names_col, values_col]].copy()
    sub[values_col] = pd.to_numeric(sub[values_col], errors="coerce")
    sub = sub.dropna(subset=[values_col])
    if sub.empty:
        return None
    if HAS_PLOTLY:
        fig = px.pie(sub, names=names_col, values=values_col, title=title)
        if save_path:
            p = Path(save_path)
            p.parent.mkdir(parents=True, exist_ok=True)
            fig.write_html(str(p.with_suffix(".html")))
            return p.with_suffix(".html")
        return None
    if HAS_MPL:
        fig, ax = plt.subplots(figsize=(8, 8))
        ax.pie(sub[values_col], labels=sub[names_col].astype(str), autopct="%1.1f%%")
        ax.set_title(title)
        plt.tight_layout()
        if save_path:
            p = Path(save_path)
            p = p.with_suffix(".png") if p.suffix == ".html" else p
            p.parent.mkdir(parents=True, exist_ok=True)
            plt.savefig(p, dpi=150)
            plt.close()
            return p
        plt.close()
    return None


def plot_heatmap(
    df: pd.DataFrame,
    title: str = "热力图",
    save_path: Optional[Union[str, Path]] = None,
) -> Optional[Path]:
    """热力图：透视表（行为 index，列为 columns）。"""
    if df.empty:
        return None
    mat = df.select_dtypes(include="number")
    if mat.empty:
        return None
    if HAS_PLOTLY:
        fig = px.imshow(
            mat.values,
            x=list(mat.columns),
            y=[str(i) for i in mat.index],
            labels=dict(x="列", y="行", color="值"),
            title=title,
            aspect="auto",
        )
        if save_path:
            p = Path(save_path)
            p.parent.mkdir(parents=True, exist_ok=True)
            fig.write_html(str(p.with_suffix(".html")))
            return p.with_suffix(".html")
        return None
    if HAS_MPL:
        fig, ax = plt.subplots(figsize=(10, 6))
        im = ax.imshow(mat.values, aspect="auto", cmap="YlOrRd")
        ax.set_xticks(range(len(mat.columns)))
        ax.set_xticklabels(mat.columns, rotation=45, ha="right")
        ax.set_yticks(range(len(mat.index)))
        ax.set_yticklabels([str(i) for i in mat.index])
        ax.set_title(title)
        fig.colorbar(im, ax=ax)
        plt.tight_layout()
        if save_path:
            p = Path(save_path)
            p = p.with_suffix(".png") if p.suffix == ".html" else p
            p.parent.mkdir(parents=True, exist_ok=True)
            plt.savefig(p, dpi=150)
            plt.close()
            return p
        plt.close()
    return None


def plot_stacked_bar(
    df: pd.DataFrame,
    x_col: str,
    y_col: str,
    color_col: str,
    title: str = "堆叠柱状图",
    save_path: Optional[Union[str, Path]] = None,
) -> Optional[Path]:
    """长表堆叠柱：x 为类别，y 为数值，color 为系列。"""
    if df.empty or x_col not in df.columns or y_col not in df.columns or color_col not in df.columns:
        return None
    if HAS_PLOTLY:
        fig = px.bar(df, x=x_col, y=y_col, color=color_col, title=title, barmode="stack")
        if save_path:
            p = Path(save_path)
            p.parent.mkdir(parents=True, exist_ok=True)
            fig.write_html(str(p.with_suffix(".html")))
            return p.with_suffix(".html")
        return None
    if HAS_MPL:
        fig, ax = plt.subplots(figsize=(10, 5))
        pivot = df.pivot_table(index=x_col, columns=color_col, values=y_col, aggfunc="sum", fill_value=0)
        pivot.plot(kind="bar", stacked=True, ax=ax, title=title)
        ax.set_xlabel(x_col)
        ax.legend(title=color_col, bbox_to_anchor=(1.02, 1))
        plt.xticks(rotation=45, ha="right")
        plt.tight_layout()
        if save_path:
            p = Path(save_path)
            p = p.with_suffix(".png") if p.suffix == ".html" else p
            p.parent.mkdir(parents=True, exist_ok=True)
            plt.savefig(p, dpi=150)
            plt.close()
            return p
        plt.close()
    return None


def pivot_to_stacked_long(pivot_df: pd.DataFrame) -> Optional[pd.DataFrame]:
    """将透视宽表转为长表，供堆叠柱使用。"""
    if pivot_df.empty:
        return None
    tmp = pivot_df.reset_index()
    col0 = tmp.columns[0]
    long = tmp.melt(id_vars=[col0], var_name="系列", value_name="数值")
    long["数值"] = pd.to_numeric(long["数值"], errors="coerce").fillna(0)
    return long.rename(columns={col0: "类别"})
