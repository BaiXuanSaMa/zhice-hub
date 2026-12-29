# -*- coding: utf-8 -*-
"""SQLAlchemy 声明式基类与通用小工具。

命名约定固定约束/索引名，保证 SQLite 与 Postgres 的 DDL 名字一致（Alembic 升降级稳定）。
"""
from __future__ import annotations

from datetime import datetime, timezone

import sqlalchemy as sa
from sqlalchemy.orm import DeclarativeBase

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """全部 ORM 模型的基类。"""

    metadata = sa.MetaData(naming_convention=NAMING_CONVENTION)


def utcnow() -> datetime:
    """统一的时间戳来源：UTC aware datetime（契约 §10 N-05：DB 存 UTC）。"""
    return datetime.now(timezone.utc)
