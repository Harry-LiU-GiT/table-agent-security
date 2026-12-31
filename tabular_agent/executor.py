# -*- coding: utf-8 -*-
"""
兼容入口：执行逻辑已迁至 execution 包，此处仅转发以保持 from tabular_agent.executor import execute 不变。
"""

from .execution import (
    _build_suggest_summary,
    _extract_data_insights,
    execute,
    format_result,
)

__all__ = ["execute", "format_result", "_extract_data_insights", "_build_suggest_summary"]
