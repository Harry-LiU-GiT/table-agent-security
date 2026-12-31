"""
表格智能体 (Tabular Agent)
销售数据分析智能体：自然语言驱动的表格查询、趋势分析、对比、异常检测与智能建议。
"""

import logging

__version__ = "0.2.0"

logging.getLogger("tabular_agent").addHandler(logging.NullHandler())

from .loader import load_table
from .schema import get_schema
from .data_processor import load_and_preprocess, get_enhanced_schema
from .agent import TabularAgent, run_agent
from .db_loader import load_dataframe_from_database

__all__ = [
    "load_table",
    "get_schema",
    "load_and_preprocess",
    "get_enhanced_schema",
    "TabularAgent",
    "run_agent",
    "load_dataframe_from_database",
]
