# -*- coding: utf-8 -*-
"""SQLite 连接管理 / 兼容层。

v2.0（C1）后：
- 业务写读统一走 SQLAlchemy（`data_access/repository.py` + `db.session`）；
- 本模块保留 `query_all` / `query_one` / `execute` 轻量查询接口与 `get_conn`（旧调用方兼容），
  仅面向本地 SQLite；Postgres 部署请走 repository / db.session。
- `init_db()` 改为 SQLAlchemy metadata 建表（含 v2 新表），schema.sql 保留为历史基线参考，不再作为建表来源。

护栏（本轮新增）：
    本模块用标准库 sqlite3 直连本地文件，**在 Postgres 部署下会连到一个空的本地 SQLite**，
    表现为"数据莫名消失"。所以每个入口先校验 DATABASE_URL：一旦是 postgresql，立刻
    RuntimeError('legacy sqlite shim used under Postgres')，把静默错配变成显式崩溃。
"""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager

from config.settings import DB_PATH


def _assert_sqlite_backend() -> None:
    """DATABASE_URL 指向 Postgres 时禁止使用本模块的 sqlite3 兼容层。"""
    url = (os.getenv("DATABASE_URL") or "").strip().lower()
    if url.startswith("postgresql") or url.startswith("postgres"):
        raise RuntimeError(
            "legacy sqlite shim used under Postgres：DATABASE_URL 指向 Postgres，"
            "请改用 data_access.repository / db.session（本模块只支持本地 SQLite）"
        )


def get_conn() -> sqlite3.Connection:
    """打开一个连接（行工厂设为 dict 风格，便于直接转 JSON）。"""
    _assert_sqlite_backend()
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def init_db() -> None:
    """建表（幂等，可重复调用）。应用启动时调用一次；v2 表与旧表统一由 ORM metadata 创建。"""
    from db.session import init_db as create_schema

    _assert_sqlite_backend()
    create_schema()


@contextmanager
def session():
    """自动提交 / 回滚 / 关闭的连接上下文。"""
    _assert_sqlite_backend()
    conn = get_conn()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def query_all(sql: str, params: tuple = ()) -> list[dict]:
    _assert_sqlite_backend()
    with session() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def query_one(sql: str, params: tuple = ()) -> dict | None:
    _assert_sqlite_backend()
    with session() as conn:
        row = conn.execute(sql, params).fetchone()
        return dict(row) if row else None


def execute(sql: str, params: tuple = ()) -> int:
    _assert_sqlite_backend()
    with session() as conn:
        cur = conn.execute(sql, params)
        return cur.lastrowid or cur.rowcount
