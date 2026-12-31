# -*- coding: utf-8 -*-
"""
从数据库只读加载 DataFrame。支持 SQLite 文件路径与 SQLAlchemy URL。

论文/实验对比说明：
- 与「上传 CSV/Excel」相比，直连可把聚合下推到库端（本函数仍是一次性 read_sql 拉入内存，适合中等规模）。
- PostgreSQL 示例：`postgresql+psycopg2://用户:密码@主机:5432/库名`
- MySQL 示例：`mysql+pymysql://用户:密码@主机:3306/库名`（需安装 pymysql）
- 延迟主要取决于网络与结果行数；超大结果集应先在库内 SELECT 聚合再加载。
"""

from typing import Optional

import pandas as pd


def load_dataframe_from_database(
    url_or_path: str,
    *,
    table: Optional[str] = None,
    sql: Optional[str] = None,
) -> pd.DataFrame:
    """
    :param url_or_path: SQLAlchemy URL，或 SQLite 文件路径（如 sqlite:///./data.db）
    :param table: 表名（与 sql 二选一）
    :param sql: 自定义 SELECT（与 table 二选一）
    """
    if not url_or_path or not url_or_path.strip():
        raise ValueError("数据库 URL 或路径不能为空。")
    if not table and not sql:
        raise ValueError("请指定 table 或 sql 之一。")
    if table and sql:
        raise ValueError("table 与 sql 不能同时指定。")

    try:
        from sqlalchemy import create_engine
    except ImportError as e:
        raise ImportError("请安装 sqlalchemy：pip install sqlalchemy") from e

    engine = create_engine(url_or_path, future=True)
    if sql:
        with engine.connect() as conn:
            return pd.read_sql(sql, conn)
    with engine.connect() as conn:
        return pd.read_sql_table(table, conn)
