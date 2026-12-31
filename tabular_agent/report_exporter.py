# -*- coding: utf-8 -*-
"""
报告导出模块：将分析结果导出为 HTML 报告。
"""

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd


def _df_to_html_table(df: Any) -> str:
    """将 DataFrame 转为 HTML 表格。"""
    if df is None:
        return ""
    if isinstance(df, pd.DataFrame):
        return df.to_html(classes="data-table", index=False, escape=False)
    if isinstance(df, dict):
        return "<table class='data-table'><tr><th>指标</th><th>值</th></tr>" + "".join(
            f"<tr><td>{k}</td><td>{v}</td></tr>" for k, v in df.items()
        ) + "</table>"
    return str(df)


def export_report(
    title: str,
    sections: List[Dict[str, Any]],
    output_path: Optional[Path] = None,
) -> Tuple[str, Optional[Path]]:
    """
    导出分析报告为 HTML。
    :param title: 报告标题
    :param sections: [{"title": "xxx", "content": "文本或DataFrame", "chart_path": "可选"}]
    :param output_path: 输出路径，None 则返回 HTML 字符串
    :return: (html_string, path_or_none)
    """
    html_parts = [
        "<!DOCTYPE html><html><head><meta charset='utf-8'>",
        "<title>%s</title>" % title,
        "<style>",
        "body{font-family:system-ui,sans-serif;margin:2em;padding:0;background:#fafafa}",
        "h1{color:#333;border-bottom:2px solid #4a90d9}",
        "h2{color:#555;margin-top:2em}",
        ".data-table{border-collapse:collapse;width:100%;margin:1em 0}",
        ".data-table th,.data-table td{border:1px solid #ddd;padding:8px;text-align:left}",
        ".data-table th{background:#4a90d9;color:white}",
        ".section{margin:1em 0;padding:1em;background:white;border-radius:8px;box-shadow:0 1px 3px rgba(0,0,0,.1)}",
        "img{max-width:100%;height:auto}",
        "</style></head><body>",
        f"<h1>{title}</h1>",
    ]
    for sec in sections:
        html_parts.append("<div class='section'>")
        html_parts.append(f"<h2>{sec.get('title', '')}</h2>")
        content = sec.get("content")
        if content is not None:
            if isinstance(content, pd.DataFrame):
                html_parts.append(_df_to_html_table(content))
            elif isinstance(content, str):
                html_parts.append(f"<p>{content.replace(chr(10), '<br>')}</p>")
            else:
                html_parts.append(str(content))
        chart = sec.get("chart_path")
        if chart and Path(chart).exists():
            html_parts.append(f"<p><img src='{Path(chart).resolve()}' alt='chart' /></p>")
        html_parts.append("</div>")
    html_parts.append("</body></html>")
    html = "\n".join(html_parts)

    if output_path:
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(html, encoding="utf-8")
        return html, output_path
    return html, None
