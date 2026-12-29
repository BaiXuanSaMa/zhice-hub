# -*- coding: utf-8 -*-
"""0004_indexes：补上高频查询索引，并修正 chat_messages 的索引列。

为什么现在补：
1. `students.college` 是教师端"本院学生"过滤条件，全表扫描在校级规模下不可接受；
2. `chat_sessions(user_id, updated_at)` 支撑"我的会话列表按最近更新排序"；
3. `audit_log(actor_id, created_at)` 支撑"某账号最近做了什么"的取证查询；
4. `ix_chat_messages_session_created` 原本是 `(session_id, created_at)`，但取最近 N 条
   的消息查询按**自增主键 id** 倒序（同一毫秒内写入时 created_at 会并列，排序不稳定），
   所以把该索引改成 `(session_id, id)`，与真实排序口径一致。

方言差异：SQLite 不支持 `ALTER INDEX`，改索引只能 drop + create，因此统一下降级为
drop_index + create_index 组合（Postgres 同样适用）。downgrade 会把索引完整还原。

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-21
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0004"
down_revision: Union[str, Sequence[str], None] = "0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index("ix_students_college", "students", ["college"], unique=False)
    op.create_index("ix_chat_sessions_user_updated", "chat_sessions",
                    ["user_id", "updated_at"], unique=False)
    op.create_index("ix_audit_log_actor_created", "audit_log",
                    ["actor_id", "created_at"], unique=False)
    # (session_id, created_at) -> (session_id, id)：消息取最近 N 条按 id 倒序，
    # created_at 同毫秒并列时排序不稳定，索引必须与真实排序口径一致。
    op.drop_index("ix_chat_messages_session_created", table_name="chat_messages")
    op.create_index("ix_chat_messages_session_created", "chat_messages",
                    ["session_id", "id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_chat_messages_session_created", table_name="chat_messages")
    op.create_index("ix_chat_messages_session_created", "chat_messages",
                    ["session_id", "created_at"], unique=False)
    op.drop_index("ix_audit_log_actor_created", table_name="audit_log")
    op.drop_index("ix_chat_sessions_user_updated", table_name="chat_sessions")
    op.drop_index("ix_students_college", table_name="students")
