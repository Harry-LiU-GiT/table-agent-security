# -*- coding: utf-8 -*-
"""
智能体会话侧状态：清洗次数、撤销栈（用于 nl_sql_clean 误操作恢复）。
"""

from typing import List, Optional

import pandas as pd


class AgentSessionState:
    """跟踪内存表变更，支持有限次撤销。"""

    def __init__(self, max_undo: int = 5):
        self.max_undo = max(1, int(max_undo))
        self._undo_stack: List[pd.DataFrame] = []
        self.clean_mutation_count: int = 0
        self.pending_clarification: Optional[dict] = None
        self.pending_high_risk_action: Optional[dict] = None

    def push_snapshot(self, df: pd.DataFrame) -> None:
        """在执行写回内存的清洗 SQL 之前调用，保存当前表快照。"""
        self._undo_stack.append(df.copy())
        while len(self._undo_stack) > self.max_undo:
            self._undo_stack.pop(0)

    def record_clean_applied(self) -> None:
        self.clean_mutation_count += 1

    def pop_undo_snapshot(self) -> Optional[pd.DataFrame]:
        """取出最近一次清洗前的表；若无则 None。"""
        if not self._undo_stack:
            return None
        return self._undo_stack.pop()

    @property
    def has_undo(self) -> bool:
        return bool(self._undo_stack)

    def set_pending_clarification(self, payload: dict) -> None:
        self.pending_clarification = dict(payload or {})

    def clear_pending_clarification(self) -> None:
        self.pending_clarification = None

    def set_pending_high_risk_action(self, payload: dict) -> None:
        self.pending_high_risk_action = dict(payload or {})

    def clear_pending_high_risk_action(self) -> None:
        self.pending_high_risk_action = None
