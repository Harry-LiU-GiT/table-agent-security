# -*- coding: utf-8 -*-
"""
多表管理：支持加载多张表、自动检测关联键、执行 JOIN 合并。
"""

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import pandas as pd

from .data_processor import load_and_preprocess


class MultiTableManager:
    """多表管理器：存储多张表，支持按关联键合并。"""

    def __init__(self):
        self.tables: Dict[str, pd.DataFrame] = {}
        self._current: Optional[str] = None  # 当前主分析表名

    def add_table(self, name: str, df: pd.DataFrame) -> None:
        """添加一张表。"""
        self.tables[name] = df
        if self._current is None:
            self._current = name

    def add_from_path(self, path: Union[str, Path], name: Optional[str] = None) -> str:
        """从文件加载表，返回表名。"""
        path = Path(path)
        name = name or path.stem
        df = load_and_preprocess(path)
        self.add_table(name, df)
        return name

    def get_table(self, name: Optional[str] = None) -> Optional[pd.DataFrame]:
        """获取表，默认返回当前表。"""
        name = name or self._current
        return self.tables.get(name) if name else None

    def get_current_name(self) -> Optional[str]:
        return self._current

    def set_current(self, name: str) -> bool:
        """设置当前分析表。"""
        if name in self.tables:
            self._current = name
            return True
        return False

    def list_tables(self) -> List[Tuple[str, int, int]]:
        """返回 [(表名, 行数, 列数), ...]"""
        return [(n, df.shape[0], df.shape[1]) for n, df in self.tables.items()]

    def _find_join_keys(self, name1: str, name2: str) -> List[str]:
        """自动检测两表的公共列作为关联键。"""
        plan = self.suggest_join_plan(name1, name2)
        keys = plan.get("keys") or []
        return list(keys[:1]) if keys else []

    @staticmethod
    def _is_id_like(col: str) -> bool:
        s = str(col).lower()
        return any(k in s for k in ("id", "编号", "代码", "code"))

    def _score_join_key(self, df1: pd.DataFrame, df2: pd.DataFrame, col: str) -> Dict[str, Any]:
        reasons: List[str] = []
        score = 0.45
        if self._is_id_like(col):
            score += 0.25
            reasons.append("列名呈现 ID 特征")
        n1 = len(df1)
        n2 = len(df2)
        u1 = int(df1[col].nunique(dropna=True)) if col in df1.columns else 0
        u2 = int(df2[col].nunique(dropna=True)) if col in df2.columns else 0
        r1 = (u1 / n1) if n1 > 0 else 0.0
        r2 = (u2 / n2) if n2 > 0 else 0.0
        if max(r1, r2) >= 0.6:
            score += 0.15
            reasons.append("至少一侧基数较高，连接区分度较好")
        elif max(r1, r2) <= 0.1:
            score -= 0.15
            reasons.append("两侧基数偏低，可能产生多对多扩张")
        null1 = float(df1[col].isna().mean()) if n1 > 0 else 0.0
        null2 = float(df2[col].isna().mean()) if n2 > 0 else 0.0
        if max(null1, null2) > 0.3:
            score -= 0.10
            reasons.append("缺失比例偏高")
        score = max(0.05, min(0.99, score))
        return {
            "column": col,
            "score": score,
            "reasons": reasons,
            "left_unique_ratio": round(r1, 4),
            "right_unique_ratio": round(r2, 4),
            "left_null_ratio": round(null1, 4),
            "right_null_ratio": round(null2, 4),
        }

    def suggest_join_plan(self, name1: str, name2: str) -> Dict[str, Any]:
        """
        给出连接键建议与置信度：
        - method=join: 有公共列
        - method=concat: 无公共列但可按行拼接
        - method=none: 无法自动合并
        """
        df1, df2 = self.tables.get(name1), self.tables.get(name2)
        if df1 is None or df2 is None:
            return {"method": "none", "keys": [], "confidence": 0.0, "candidates": [], "reason": "表不存在"}
        common = sorted(set(df1.columns) & set(df2.columns))
        if common:
            cands = [self._score_join_key(df1, df2, c) for c in common]
            cands.sort(key=lambda x: x.get("score", 0), reverse=True)
            best = cands[0]
            return {
                "method": "join",
                "keys": [best["column"]],
                "confidence": float(best["score"]),
                "candidates": cands,
                "reason": "自动检测公共列并按置信度排序",
            }
        if list(df1.columns) == list(df2.columns):
            return {
                "method": "concat",
                "keys": [],
                "confidence": 0.7,
                "candidates": [],
                "reason": "列结构一致，可按行拼接",
            }
        return {
            "method": "none",
            "keys": [],
            "confidence": 0.0,
            "candidates": [],
            "reason": "无公共列且列结构不一致",
        }

    def merge(
        self,
        name1: str,
        name2: str,
        on: Optional[List[str]] = None,
        how: str = "inner",
        result_name: Optional[str] = None,
    ) -> Tuple[str, pd.DataFrame]:
        """
        合并两张表。
        :return: (结果表名, 合并后的 DataFrame)
        """
        df1 = self.tables.get(name1)
        df2 = self.tables.get(name2)
        if df1 is None or df2 is None:
            raise ValueError(f"表不存在: {name1} 或 {name2}")

        join_keys = on or self._find_join_keys(name1, name2)
        if not join_keys:
            # 无公共列时尝试按行索引拼接（concat）
            return self._concat_tables(name1, name2, result_name)

        merged = pd.merge(df1, df2, on=join_keys, how=how, suffixes=("_左", "_右"))
        result_name = result_name or f"{name1}_合并_{name2}"
        self.tables[result_name] = merged
        self._current = result_name
        return result_name, merged

    def _concat_tables(self, name1: str, name2: str, result_name: Optional[str]) -> Tuple[str, pd.DataFrame]:
        """无公共列时按行拼接（适用于结构相同的表）。"""
        df1, df2 = self.tables[name1], self.tables[name2]
        if list(df1.columns) != list(df2.columns):
            raise ValueError(f"两表列结构不同，无法按行拼接。表1列: {list(df1.columns)}, 表2列: {list(df2.columns)}")
        merged = pd.concat([df1, df2], ignore_index=True)
        result_name = result_name or f"{name1}_拼接_{name2}"
        self.tables[result_name] = merged
        self._current = result_name
        return result_name, merged

    def get_schema_summary(self) -> str:
        """获取所有表的 schema 摘要。"""
        parts = ["已加载的表："]
        for name, df in self.tables.items():
            cur = " (当前)" if name == self._current else ""
            parts.append(f"  - {name}{cur}: {df.shape[0]} 行 × {df.shape[1]} 列")
        return "\n".join(parts)

    def get_tables_overview(self) -> str:
        """获取每张表的详细概况：表名、行数列数、列名及类型。"""
        parts = ["各表概况：\n"]
        for name, df in self.tables.items():
            cur = " (当前分析表)" if name == self._current else ""
            parts.append(f"【{name}】{cur}")
            parts.append(f"  行数: {df.shape[0]}, 列数: {df.shape[1]}")
            parts.append(f"  列: {', '.join(df.columns.tolist())}")
            dtypes = df.dtypes.astype(str)
            type_str = ", ".join(f"{c}({dtypes.get(c, '?')})" for c in df.columns[:5])
            if len(df.columns) > 5:
                type_str += "..."
            parts.append(f"  类型: {type_str}")
            parts.append("")
        return "\n".join(parts).strip()


def detect_join_keys(df1: pd.DataFrame, df2: pd.DataFrame) -> List[str]:
    """检测两表可用的关联键。"""
    common = set(df1.columns) & set(df2.columns)
    return list(common)
