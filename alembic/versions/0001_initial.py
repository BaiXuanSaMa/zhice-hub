# -*- coding: utf-8 -*-
"""0001_initial：v1 既有四张表（students / courses / sutuo_records / tool_audit）。

口径：字段/类型/索引与 data_access/schema.sql 的 SQLite 语义一致；布尔用 INTEGER、
时间戳用 TEXT（legacy 语义冻结，契约 §1.1）。Postgres 同样可建，无 SQLite 专属语法。

Revision ID: 0001
Revises: None
Create Date: 2026-11-26
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ---------------------------------------------------------------- 学生
    op.create_table(
        "students",
        sa.Column("student_id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("college", sa.Text(), nullable=True),
        sa.Column("major", sa.Text(), nullable=True),
        sa.Column("grade", sa.Integer(), nullable=True),
        sa.Column("edu_type", sa.Text(), server_default=sa.text("'本科'"), nullable=True),
        sa.Column("completed_semesters", sa.Integer(), server_default=sa.text("0"), nullable=True),
        sa.Column("total_credits", sa.Float(), server_default=sa.text("0"), nullable=True),
        sa.Column("failed_courses", sa.Integer(), server_default=sa.text("0"), nullable=True),
        sa.Column("thesis_passed", sa.Integer(), server_default=sa.text("0"), nullable=True),
        sa.Column("updated_at", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("student_id"),
    )

    # ---------------------------------------------------------------- 课程
    op.create_table(
        "courses",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("student_id", sa.Text(), nullable=False),
        sa.Column("term", sa.Text(), nullable=True),
        sa.Column("course_code", sa.Text(), nullable=True),
        sa.Column("course_name", sa.Text(), nullable=False),
        sa.Column("credit", sa.Float(), server_default=sa.text("0"), nullable=True),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("course_type", sa.Text(), nullable=True),
        sa.Column("passed", sa.Integer(), server_default=sa.text("1"), nullable=True),
        sa.ForeignKeyConstraint(
            ["student_id"], ["students.student_id"], name="fk_courses_student_id_students",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "student_id", "term", "course_code", "course_name",
            name="uq_courses_student_term_code_name",
        ),
    )
    op.create_index("ix_courses_student", "courses", ["student_id"], unique=False)

    # ---------------------------------------------------------------- 素拓记录
    op.create_table(
        "sutuo_records",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("student_id", sa.Text(), nullable=False),
        sa.Column("item_id", sa.Text(), nullable=False),
        sa.Column("module", sa.Text(), nullable=False),
        sa.Column("params_json", sa.Text(), server_default=sa.text("'{}'"), nullable=True),
        sa.Column("credits", sa.Float(), nullable=False),
        sa.Column("term", sa.Text(), nullable=True),
        sa.Column("evidence", sa.Text(), nullable=True),
        sa.Column("source", sa.Text(), server_default=sa.text("'manual'"), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["student_id"], ["students.student_id"],
            name="fk_sutuo_records_student_id_students", ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_sutuo_student", "sutuo_records", ["student_id"], unique=False)

    # ---------------------------------------------------------------- 工具审计
    op.create_table(
        "tool_audit",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("session_id", sa.Text(), nullable=True),
        sa.Column("student_id", sa.Text(), nullable=True),
        sa.Column("tool_name", sa.Text(), nullable=False),
        sa.Column("params_json", sa.Text(), nullable=True),
        sa.Column("result_json", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("tool_audit")
    op.drop_index("ix_sutuo_student", table_name="sutuo_records")
    op.drop_table("sutuo_records")
    op.drop_index("ix_courses_student", table_name="courses")
    op.drop_table("courses")
    op.drop_table("students")
