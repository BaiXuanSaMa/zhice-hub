# -*- coding: utf-8 -*-
"""Alembic 运行环境（v2.0, C1）。

数据库 URL 解析顺序：
1. `alembic -x db_url=sqlite:///...`（测试/一次性建库用）
2. 环境变量 `DATABASE_URL`
3. config.settings.DB_PATH（本地 SQLite 默认）

生产：`alembic upgrade head`（Postgres）；本地：`alembic upgrade head`（SQLite）。
"""
from __future__ import annotations

import os
import sys
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import engine_from_config, pool

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from db.models import Base  # noqa: E402
from db.session import database_url  # noqa: E402

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def include_object(obj, name, type_, reflected, compare_to):  # noqa: ANN001 - Alembic 回调
    """autogenerate 白名单：跳过向量列与 pg-only hnsw 索引。

    - policy_clauses.embedding 是 dialect 变体类型（Vector/JSON），autogenerate 无法可靠比较，
      由 0002 迁移按方言手写保证；SQLite 测试不启用向量。
    - ix_policy_clauses_embedding_hnsw 只在 Postgres 建，SQLite 侧不存在，避免误判。
    """
    if type_ == "column" and name == "embedding":
        return False
    if type_ == "index" and name == "ix_policy_clauses_embedding_hnsw":
        return False
    return True


def _database_url() -> str:
    xargs = context.get_x_argument(as_dictionary=True)
    explicit = (xargs.get("db_url") or os.getenv("DATABASE_URL") or "").strip()
    if explicit:
        if explicit.startswith("postgresql://"):
            explicit = "postgresql+psycopg://" + explicit[len("postgresql://"):]
        return explicit
    return database_url()


def run_migrations_offline() -> None:
    """离线模式：只生成 SQL（`alembic upgrade head --sql`），不连数据库。"""
    url = _database_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        render_as_batch=url.startswith("sqlite"),
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """在线模式：连库执行迁移。"""
    url = _database_url()
    section = config.get_section(config.config_ini_section) or {}
    section["sqlalchemy.url"] = url
    connectable = engine_from_config(
        section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        future=True,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            render_as_batch=connection.dialect.name == "sqlite",
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()