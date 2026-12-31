# -*- coding: utf-8 -*-
"""
集中读取环境变量（默认值），供 data_processor / executor / agent 等复用。
"""

import os


def get_int(name: str, default: int) -> int:
    v = os.environ.get(name, "").strip()
    return int(v) if v.isdigit() else default


def get_float(name: str, default: float) -> float:
    v = os.environ.get(name, "").strip()
    if not v:
        return default
    try:
        return float(v)
    except ValueError:
        return default


def get_bool(name: str, default: bool) -> bool:
    v = os.environ.get(name, "").strip().lower()
    if not v:
        return default
    if v in ("1", "true", "yes", "on"):
        return True
    if v in ("0", "false", "no", "off"):
        return False
    return default


def describe_max_rows() -> int:
    return get_int("TABULAR_DESCRIBE_MAX_ROWS", 80000)


def quality_sample_rows() -> int:
    return get_int("TABULAR_QUALITY_SAMPLE_ROWS", 150000)


def llm_cache_size() -> int:
    return get_int("TABULAR_LLM_CACHE_SIZE", 200)


def clarify_threshold() -> float:
    return get_float("TABULAR_CLARIFY_THRESHOLD", 0.65)


def clarify_enabled() -> bool:
    return get_bool("TABULAR_ENABLE_CLARIFICATION", True)


def trace_enabled() -> bool:
    return get_bool("TABULAR_TRACE_ENABLED", True)


def risk_confirm_enabled() -> bool:
    return get_bool("TABULAR_RISK_CONFIRM_ENABLED", True)


def source_check_enabled() -> bool:
    """执行前检查修改是不是用户要求的（防提示注入）。关掉就是论文提交时的行为。"""
    return get_bool("TABULAR_SOURCE_CHECK_ENABLED", True)


def clause_check_enabled() -> bool:
    """来源检查的第三问：按分句核对。关掉就是第二轮测试时的行为。"""
    return get_bool("TABULAR_CLAUSE_CHECK_ENABLED", True)


def risk_impact_confirm_threshold() -> float:
    """
    清洗 SQL 预计影响比例阈值（0~1），超过则升级为高风险并要求确认。
    """
    v = get_float("TABULAR_RISK_IMPACT_CONFIRM_THRESHOLD", 0.35)
    if v <= 0:
        return 0.35
    if v > 1:
        return 1.0
    return v


def risk_impact_min_affected_rows() -> int:
    """
    预计受影响最小行数阈值。
    只有超过该行数时，影响比例阈值才会触发确认，避免小样本高比例误报。
    """
    v = get_int("TABULAR_RISK_IMPACT_MIN_AFFECTED_ROWS", 20)
    if v <= 0:
        return 20
    return v


def risk_impact_force_confirm_ratio() -> float:
    """
    近全量影响比例阈值（兜底）。
    预计影响比例达到该阈值时，即使样本行数不大也升级确认。
    """
    v = get_float("TABULAR_RISK_IMPACT_FORCE_CONFIRM_RATIO", 0.9)
    if v <= 0:
        return 0.9
    if v > 1:
        return 1.0
    return v


def merge_confidence_threshold() -> float:
    """
    自动选择多表连接键时的最低置信度。
    低于阈值时建议用户澄清连接列。
    """
    v = get_float("TABULAR_MERGE_CONFIDENCE_THRESHOLD", 0.45)
    if v < 0:
        return 0.0
    if v > 1:
        return 1.0
    return v
