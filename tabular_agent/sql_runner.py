# -*- coding: utf-8 -*-
"""
受限 Text-to-SQL：
- 只读查询：SELECT（DuckDB 优先，否则 SQLite）
- 数据清洗：UPDATE / DELETE（仅在内存 SQLite 上执行，结果写回 DataFrame）

安全设计（论文可述）：
- 仅注册当前分析用的一张内存表，不暴露文件路径与 ATTACH/PRAGMA。
- 拒绝多语句（分号拼接）、超长 SQL（长度上限 _SQL_MAX_LEN）。
- SELECT 路径禁止写操作关键字；清洗路径仅允许 UPDATE/DELETE 且目标表名固定，DELETE 须含 WHERE。
- 不执行用户机器上的任意文件或扩展加载；与真实数据库直连无关（直连只读见 db_loader）。
"""

import re
from typing import Any, Dict, Optional, Tuple

import pandas as pd

from .config import (
    risk_impact_confirm_threshold,
    risk_impact_force_confirm_ratio,
    risk_impact_min_affected_rows,
)
from .risk_policy import apply_impact_adjustment, classify_sql_risk

_FORBIDDEN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|ATTACH|DETACH|COPY|PRAGMA|EXEC|EXECUTE|VACUUM|REPLACE)\b",
    re.I,
)

# 清洗语句中禁止出现的高危关键字（子查询内允许 SELECT）
_CLEAN_FORBIDDEN = re.compile(
    r"\b(INSERT|DROP|ALTER|CREATE|ATTACH|DETACH|COPY|PRAGMA|EXEC|EXECUTE|VACUUM|REPLACE|TRUNCATE)\b",
    re.I,
)

_SQL_MAX_LEN = 2000

# 执行安全上限
SQL_MAX_RESULT_ROWS = 10000
SQL_MAX_CLEAN_AFFECTED_ROWS = 5000
SQL_DUCKDB_TIMEOUT_MS = 5000


def _single_statement(sql: str) -> Tuple[Optional[str], str]:
    """提取唯一一条语句；若多条则返回错误。"""
    if not sql or not isinstance(sql, str):
        return "SQL 为空。", ""
    s = sql.strip()
    if ";" in s:
        parts = [p.strip() for p in s.split(";") if p.strip()]
        if len(parts) != 1:
            return "仅支持单条 SQL 语句，且不能包含分号拼接多条。", ""
        s = parts[0]
    return None, s


def _normalize_table_aliases(sql: str, table_name: str) -> str:
    """将常见占位表名替换为实际注册的表名。"""
    sql_use = sql.strip()
    for alias in ("main_table", "data", "sales", "df"):
        if re.search(rf"\b{alias}\b", sql_use, re.I):
            sql_use = re.sub(rf"\b{alias}\b", table_name, sql_use, flags=re.I)
    return sql_use


def _extract_cleaning_where_clause(sql: str, table_name: str) -> Optional[str]:
    """提取 UPDATE/DELETE 的 WHERE 条件（仅用于影响范围估计）。"""
    s = (sql or "").strip()
    t = re.escape(table_name)
    m_up = re.match(rf"^\s*UPDATE\s+{t}\s+SET\b[\s\S]*?\bWHERE\b\s+([\s\S]+)$", s, re.I)
    if m_up:
        return (m_up.group(1) or "").strip()
    m_del = re.match(rf"^\s*DELETE\s+FROM\s+{t}\b[\s\S]*?\bWHERE\b\s+([\s\S]+)$", s, re.I)
    if m_del:
        return (m_del.group(1) or "").strip()
    return None


def validate_select_sql(sql: str) -> Optional[str]:
    """若 SQL 不安全则返回错误信息，否则 None。"""
    err, s = _single_statement(sql)
    if err:
        return err
    if not re.match(r"^\s*SELECT\b", s, re.I):
        return "仅支持 SELECT 查询。"
    if _FORBIDDEN.search(s):
        return "SQL 包含禁止关键字（仅允许只读 SELECT）。"
    if len(s) > _SQL_MAX_LEN:
        return "SQL 过长。"
    return None


def validate_cleaning_sql(sql: str, table_name: str = "t") -> Optional[str]:
    """
    清洗类 SQL：仅允许 UPDATE 表 SET ... 或 DELETE FROM 表 WHERE ...。
    DELETE 必须带 WHERE，避免误删全表；需清空时可写 WHERE 1=1。
    """
    if not re.match(r"^[a-zA-Z_][a-zA-Z0-9_]*$", table_name):
        return "内部错误：非法表名。"
    err, s = _single_statement(sql)
    if err:
        return err
    if len(s) > _SQL_MAX_LEN:
        return "SQL 过长。"
    if _CLEAN_FORBIDDEN.search(s):
        return "清洗 SQL 包含禁止关键字（仅允许 UPDATE / DELETE，禁止 INSERT/DROP/ALTER 等）。"
    t = re.escape(table_name)
    is_update = re.match(rf"^\s*UPDATE\s+{t}\b", s, re.I)
    is_delete = re.match(rf"^\s*DELETE\s+FROM\s+{t}\b", s, re.I)
    if not is_update and not is_delete:
        return f"仅支持 UPDATE {table_name} ... SET ... 或 DELETE FROM {table_name} WHERE ...（当前表名请用 {table_name}）。"
    if is_update and not re.search(r"\bSET\b", s, re.I):
        return "UPDATE 必须包含 SET 子句。"
    if is_delete and not re.search(r"\bWHERE\b", s, re.I):
        return "DELETE 必须带 WHERE 子句；若确需删除全部行请使用 WHERE 1=1。"
    return None


def estimate_cleaning_impact_on_dataframe(
    sql: str,
    df: pd.DataFrame,
    table_name: str = "t",
) -> Tuple[Optional[str], Dict[str, Any]]:
    """
    估计清洗 SQL 的影响范围（目标行数与占比）。
    注意：为快速估计而设计，复杂 SQL 下可能返回 unknown。
    """
    err = validate_cleaning_sql(sql, table_name)
    if err:
        return err, {"estimated_affected_rows": None, "total_rows": len(df), "impact_ratio": None}
    sql_use = _normalize_table_aliases(sql, table_name)
    total_rows = int(len(df))
    where_clause = _extract_cleaning_where_clause(sql_use, table_name)
    if where_clause is None:
        # UPDATE 无 WHERE 会命中全表；DELETE 无 WHERE 已被校验拒绝
        est = total_rows
        ratio = (float(est) / float(total_rows)) if total_rows > 0 else 0.0
        return None, {"estimated_affected_rows": est, "total_rows": total_rows, "impact_ratio": ratio}

    import sqlite3

    conn = None
    try:
        conn = sqlite3.connect(":memory:")
        df.to_sql(table_name, conn, index=False, if_exists="replace")
        q = f'SELECT COUNT(*) AS n FROM "{table_name}" WHERE {where_clause}'
        est = int(pd.read_sql_query(q, conn).iloc[0, 0])
        ratio = (float(est) / float(total_rows)) if total_rows > 0 else 0.0
        return None, {"estimated_affected_rows": est, "total_rows": total_rows, "impact_ratio": ratio}
    except Exception as e:
        return f"影响范围估计失败：{e}", {"estimated_affected_rows": None, "total_rows": total_rows, "impact_ratio": None}
    finally:
        if conn is not None:
            conn.close()


def run_safe_sql_on_dataframe(
    sql: str,
    df: pd.DataFrame,
    table_name: str = "t",
) -> Tuple[Optional[str], Optional[pd.DataFrame]]:
    """
    在 DataFrame 上执行安全 SELECT。表名为 table_name（默认 t）。
    :return: (错误信息, 结果 DataFrame)；成功时错误为 None。
    """
    err = validate_select_sql(sql)
    if err:
        return err, None

    sql_use = _normalize_table_aliases(sql, table_name)

    try:
        import duckdb
    except ImportError:
        duckdb = None

    if duckdb is not None:
        con = None
        try:
            con = duckdb.connect(database=":memory:")
            try:
                con.execute(f"SET statement_timeout={SQL_DUCKDB_TIMEOUT_MS}")
            except Exception:
                pass
            con.register(table_name, df)
            out = con.execute(sql_use).fetchdf()
            if len(out) > SQL_MAX_RESULT_ROWS:
                return f"查询结果行数超过上限（{SQL_MAX_RESULT_ROWS}），请缩小查询范围。", None
            return None, out
        except Exception as e:
            return f"DuckDB 执行失败：{e}", None
        finally:
            if con is not None:
                try:
                    con.close()
                except Exception:
                    pass

    # Fallback: SQLite 内存
    import sqlite3

    conn = None
    try:
        conn = sqlite3.connect(":memory:")
        df.to_sql(table_name, conn, index=False, if_exists="replace")
        out = pd.read_sql_query(sql_use, conn)
        if len(out) > SQL_MAX_RESULT_ROWS:
            return f"查询结果行数超过上限（{SQL_MAX_RESULT_ROWS}），请缩小查询范围。", None
        return None, out
    except Exception as e:
        return f"SQL 执行失败：{e}", None
    finally:
        if conn is not None:
            conn.close()


def run_cleaning_sql_on_dataframe(
    sql: str,
    df: pd.DataFrame,
    table_name: str = "t",
    *,
    return_meta: bool = False,
) -> Tuple[Optional[str], Optional[pd.DataFrame]] | Tuple[Optional[str], Optional[pd.DataFrame], Dict[str, Any]]:
    """
    在 DataFrame 的内存副本上执行 UPDATE/DELETE，返回更新后的整表。
    使用 SQLite（pandas to_sql 可写），不修改入参 df 本身。
    """
    err = validate_cleaning_sql(sql, table_name)
    if err:
        meta = {"risk_level": "high_risk", "risk_reasons": ["SQL 校验失败"], "affected_rows": None}
        if return_meta:
            return err, None, meta
        return err, None

    sql_use = _normalize_table_aliases(sql, table_name)
    risk_base = classify_sql_risk(sql_use)
    _impact_err, impact_meta = estimate_cleaning_impact_on_dataframe(sql_use, df, table_name)
    risk = apply_impact_adjustment(
        risk_base,
        estimated_affected_rows=impact_meta.get("estimated_affected_rows"),
        total_rows=impact_meta.get("total_rows"),
        impact_confirm_threshold=risk_impact_confirm_threshold(),
        impact_min_affected_rows=risk_impact_min_affected_rows(),
        impact_force_confirm_ratio=risk_impact_force_confirm_ratio(),
    )
    meta: Dict[str, Any] = {
        "risk_level": risk.get("level"),
        "risk_reasons": risk.get("reasons", []),
        "requires_confirm": bool(risk.get("requires_confirm")),
        "affected_rows": None,
        "estimated_affected_rows": impact_meta.get("estimated_affected_rows"),
        "impact_ratio": impact_meta.get("impact_ratio"),
        "total_rows": impact_meta.get("total_rows"),
        "rolled_back": False,
    }
    import sqlite3

    conn = None
    try:
        conn = sqlite3.connect(":memory:")
        df.to_sql(table_name, conn, index=False, if_exists="replace")

        conn.execute("BEGIN")
        before_changes = conn.total_changes
        conn.execute(sql_use)
        affected = conn.total_changes - before_changes
        meta["affected_rows"] = int(affected)
        if affected > SQL_MAX_CLEAN_AFFECTED_ROWS:
            conn.execute("ROLLBACK")
            meta["rolled_back"] = True
            err_msg = (
                f"清洗操作将影响 {affected} 行，超过上限（{SQL_MAX_CLEAN_AFFECTED_ROWS}）。"
                f" 请缩小条件范围或分批执行。"
            )
            if return_meta:
                return err_msg, None, meta
            return err_msg, None

        conn.execute("COMMIT")
        out = pd.read_sql_query(f'SELECT * FROM "{table_name}"', conn)
        if return_meta:
            return None, out, meta
        return None, out
    except Exception as e:
        if conn is not None:
            try:
                conn.execute("ROLLBACK")
                meta["rolled_back"] = True
            except Exception:
                pass
        err_msg = f"清洗 SQL 执行失败：{e}"
        if return_meta:
            return err_msg, None, meta
        return err_msg, None
    finally:
        if conn is not None:
            conn.close()
