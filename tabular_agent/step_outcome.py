# -*- coding: utf-8 -*-
"""判断 execute() 一步是否属于「成功但第二返回值为 None」。"""

from __future__ import annotations

# dispatch 中这几类意图成功时 result 常为 None（答案在描述字符串里）
EXECUTE_SUCCESS_WITH_NULL_RESULT = frozenset(
    {
        "shape",
        "sum",
        "mean",
        "export_table_csv",
        "export_table_excel",
    }
)


def execute_step_considered_failure(intent: str, result) -> bool:
    """用于遇错即停：True 表示本步应视为失败。"""
    intent = (intent or "").strip().lower()
    if result is not None:
        return False
    if intent in EXECUTE_SUCCESS_WITH_NULL_RESULT:
        return False
    return True
