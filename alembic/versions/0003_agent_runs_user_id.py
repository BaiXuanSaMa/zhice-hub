# -*- coding: utf-8 -*-
"""0003_agent_runs_user_id：agent_runs 增加 user_id（契约 §1.1 第 91 行 / CR-08）。

- 列定义：user_id TEXT NULL；登录运行写 users.id，匿名运行写 NULL（CR-08 匿名审计）。
- SQLite / Postgres 通用：nullable=True add_column；downgrade drop_column。
- 0002_v2 保持不动（已交付/已审查），本 revision 只做增列，可安全升降级。

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-26
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: Union[str, Sequence[str], None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("agent_runs", sa.Column("user_id", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("agent_runs", "user_id")
