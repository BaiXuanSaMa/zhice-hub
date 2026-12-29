# -*- coding: utf-8 -*-
"""数据库层：SQLAlchemy 2.0 ORM 模型 + 连接/事务管理。

- `db.models`：全部 ORM 模型（契约 §1.1，v2 全量 19 张表）
- `db.session`：`database_url()` / `get_engine()` / `session_scope()` / `configure_engine()` / `init_db()`
- `db.health`：`vector_status()`（/readyz 的向量维度校验，CR-03）

B1 的 policy/store.py 直接 `from db.models import PolicyDocument, ...` +
`from db.session import session_scope`，policy 表 SQL 由 B1 独占（CR-02）。
"""
from db.base import Base, utcnow
from db.health import vector_status
from db.session import (
    configure_engine,
    create_db_engine,
    database_url,
    get_engine,
    get_session_factory,
    init_db,
    reset_engine,
    session_scope,
)

__all__ = [
    "Base",
    "utcnow",
    "configure_engine",
    "create_db_engine",
    "database_url",
    "get_engine",
    "get_session_factory",
    "init_db",
    "reset_engine",
    "session_scope",
    "vector_status",
]