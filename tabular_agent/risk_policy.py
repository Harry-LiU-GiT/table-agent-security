# -*- coding: utf-8 -*-
"""
SQL 风险分级策略：
- read_only: 只读查询
- light_clean: 带明确 WHERE 的局部清洗
- high_risk: 可能大范围改表，需用户二次确认
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional


RISK_READ_ONLY = "read_only"
RISK_LIGHT_CLEAN = "light_clean"
RISK_HIGH = "high_risk"

_SELECT_RE = re.compile(r"^\s*SELECT\b", re.I)
_UPDATE_RE = re.compile(r"^\s*UPDATE\s+\w+\s+SET\b", re.I)
_DELETE_RE = re.compile(r"^\s*DELETE\s+FROM\s+\w+\b", re.I)
_WHERE_RE = re.compile(r"\bWHERE\b", re.I)


def classify_sql_risk(sql: str) -> Dict[str, object]:
    s = (sql or "").strip()
    reasons: List[str] = []

    if not s:
        return {"level": RISK_HIGH, "reasons": ["SQL 为空"], "requires_confirm": True}

    if _SELECT_RE.match(s):
        return {"level": RISK_READ_ONLY, "reasons": ["只读 SELECT"], "requires_confirm": False}

    if _UPDATE_RE.match(s):
        if not _WHERE_RE.search(s):
            reasons.append("UPDATE 未带 WHERE，可能全表修改")
            return {"level": RISK_HIGH, "reasons": reasons, "requires_confirm": True}
        return {"level": RISK_LIGHT_CLEAN, "reasons": ["UPDATE 带 WHERE"], "requires_confirm": False}

    if _DELETE_RE.match(s):
        if not _WHERE_RE.search(s):
            reasons.append("DELETE 未带 WHERE，可能全表删除")
            return {"level": RISK_HIGH, "reasons": reasons, "requires_confirm": True}
        if re.search(r"\bWHERE\s+1\s*=\s*1\b", s, re.I):
            reasons.append("DELETE 使用 WHERE 1=1，属于高风险全量删除")
            return {"level": RISK_HIGH, "reasons": reasons, "requires_confirm": True}
        return {"level": RISK_LIGHT_CLEAN, "reasons": ["DELETE 带 WHERE"], "requires_confirm": False}

    reasons.append("无法识别的 SQL 写操作形态")
    return {"level": RISK_HIGH, "reasons": reasons, "requires_confirm": True}


def apply_impact_adjustment(
    risk: Dict[str, object],
    *,
    estimated_affected_rows: Optional[int],
    total_rows: Optional[int],
    impact_confirm_threshold: float,
    impact_min_affected_rows: int = 1,
    impact_force_confirm_ratio: float = 0.9,
) -> Dict[str, object]:
    """
    基于预计影响范围调整风险等级。
    当预计影响比例超过阈值且受影响行数达到最小阈值时，升级为 high_risk。
    同时提供近全量影响兜底：比例超过 impact_force_confirm_ratio 时直接升级。
    """
    out = dict(risk or {})
    reasons = list(out.get("reasons") or [])
    ratio = None
    if (
        estimated_affected_rows is not None
        and total_rows is not None
        and isinstance(total_rows, int)
        and total_rows > 0
        and isinstance(estimated_affected_rows, int)
        and estimated_affected_rows >= 0
    ):
        ratio = float(estimated_affected_rows) / float(total_rows)
        out["estimated_affected_rows"] = int(estimated_affected_rows)
        out["total_rows"] = int(total_rows)
        out["impact_ratio"] = ratio
        meets_ratio = ratio >= float(impact_confirm_threshold)
        meets_min_rows = int(estimated_affected_rows) >= max(1, int(impact_min_affected_rows))
        meets_force_ratio = ratio >= float(impact_force_confirm_ratio)
        if (meets_ratio and meets_min_rows) or meets_force_ratio:
            out["level"] = RISK_HIGH
            out["requires_confirm"] = True
            if meets_force_ratio and not (meets_ratio and meets_min_rows):
                reasons.append(f"预计影响比例 {ratio:.1%} 接近全量，触发强制确认")
            else:
                reasons.append(
                    "预计影响比例 "
                    f"{ratio:.1%} 超过阈值 {float(impact_confirm_threshold):.0%}"
                    f" 且预计影响行数达到 {max(1, int(impact_min_affected_rows))}"
                )
    out["reasons"] = reasons
    if "requires_confirm" not in out:
        out["requires_confirm"] = needs_confirmation(str(out.get("level", "")))
    return out


def needs_confirmation(level: str) -> bool:
    return (level or "").strip().lower() == RISK_HIGH
