# -*- coding: utf-8 -*-
"""SQLAlchemy 2.0 ORM 模型：v2.0 全部表结构（契约 §1.1 + §10 修订）。

分两组：
1. 旧表（students / courses / sutuo_records / tool_audit）：字段与语义冻结，
   映射类型与 data_access/schema.sql 的 SQLite 行为一致（布尔用 INTEGER、时间戳用 TEXT），
   保证既有调用方与历史库数据零迁移成本。
2. v2 新表（users / teachers / guidance_* / policy_* / chat_* / agent_runs / feedback / audit_log）：
   新建表，时间统一 DateTime(timezone=True) 存 UTC；JSON 用 SQLAlchemy JSON（SQLite/PG 通用）。

CR-02：policy_* 的读写 SQL 由 B1 的 policy/store.py 独占；本文件只提供 ORM 模型，
不提供 policy 业务函数。B1 直接 import 模型 + db.session.session_scope 使用。

CR-03：policy_clauses.embedding = Vector(EMBED_DIM).with_variant(JSON, "sqlite")；
Postgres 的 CREATE EXTENSION / hnsw 索引放在 Alembic 0002 里做（SQLite 跳过）。
"""
from __future__ import annotations

import os
from datetime import date, datetime
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import TypeEngine, UserDefinedType

from db.base import Base, utcnow


# ---------------------------------------------------------------- 向量维度

def embed_dim() -> int:
    """当前 embedding 维度：优先 config.settings.EMBED_DIM，回退环境变量（CR-03）。"""
    try:
        from config.settings import EMBED_DIM  # type: ignore[attr-defined]

        return int(EMBED_DIM)
    except (ImportError, AttributeError):
        return int(os.getenv("EMBED_DIM", "1024"))


EMBED_DIM = embed_dim()

try:  # pgvector 在 Postgres 部署时安装；本地 SQLite 测试不依赖它
    from pgvector.sqlalchemy import Vector as _PgVector

    PGVECTOR_AVAILABLE = True
except Exception:  # pragmatic fallback: 没有 pgvector 时仍能 import 模型并用 SQLite 测试
    PGVECTOR_AVAILABLE = False

    class _FallbackVector(UserDefinedType):
        """pgvector 缺失时的占位类型：Postgres DDL 渲染 VECTOR(n)，SQLite 变体走 JSON。"""

        cache_ok = True

        def __init__(self, dim: int) -> None:
            self.dim = dim

        def get_col_spec(self, **kw: object) -> str:
            return f"VECTOR({self.dim})"

        def bind_processor(self, dialect: Dialect):
            return None

        def result_processor(self, dialect: Dialect, coltype: object):
            return None


def embedding_type() -> TypeEngine:
    """CR-03：Vector(EMBED_DIM).with_variant(JSON, 'sqlite')。每次返回新实例。"""
    vector_cls = _PgVector if PGVECTOR_AVAILABLE else _FallbackVector
    return vector_cls(EMBED_DIM).with_variant(JSON(), "sqlite")


# ---------------------------------------------------------------- 1. 旧表（保持语义）

class Student(Base):
    """学生基础信息（legacy，SQLite TEXT/INTEGER 语义保持不变）。"""

    __tablename__ = "students"

    student_id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    college: Mapped[str | None] = mapped_column(Text)
    major: Mapped[str | None] = mapped_column(Text)
    grade: Mapped[int | None] = mapped_column(Integer)
    edu_type: Mapped[str | None] = mapped_column(Text, server_default=sa.text("'本科'"))
    completed_semesters: Mapped[int | None] = mapped_column(Integer, server_default=sa.text("0"))
    total_credits: Mapped[float | None] = mapped_column(Float, server_default=sa.text("0"))
    failed_courses: Mapped[int | None] = mapped_column(Integer, server_default=sa.text("0"))
    thesis_passed: Mapped[int | None] = mapped_column(Integer, server_default=sa.text("0"))
    # legacy 列为 TEXT（datetime('now','localtime')），此处不设 PG 不兼容的 server_default
    updated_at: Mapped[str | None] = mapped_column(Text)


class Course(Base):
    """课程成绩（legacy）。"""

    __tablename__ = "courses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    student_id: Mapped[str] = mapped_column(
        Text, ForeignKey("students.student_id", ondelete="CASCADE"), nullable=False
    )
    term: Mapped[str | None] = mapped_column(Text)
    course_code: Mapped[str | None] = mapped_column(Text)
    course_name: Mapped[str] = mapped_column(Text, nullable=False)
    credit: Mapped[float | None] = mapped_column(Float, server_default=sa.text("0"))
    score: Mapped[float | None] = mapped_column(Float)
    course_type: Mapped[str | None] = mapped_column(Text)
    passed: Mapped[int | None] = mapped_column(Integer, server_default=sa.text("1"))

    __table_args__ = (
        UniqueConstraint(
            "student_id", "term", "course_code", "course_name",
            name="uq_courses_student_term_code_name",
        ),
        Index("ix_courses_student", "student_id"),
    )


class SutuoRecord(Base):
    """素拓学分记录（legacy，学分由规则引擎计算）。"""

    __tablename__ = "sutuo_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    student_id: Mapped[str] = mapped_column(
        Text, ForeignKey("students.student_id", ondelete="CASCADE"), nullable=False
    )
    item_id: Mapped[str] = mapped_column(Text, nullable=False)
    module: Mapped[str] = mapped_column(Text, nullable=False)
    params_json: Mapped[str | None] = mapped_column(Text, server_default=sa.text("'{}'"))
    credits: Mapped[float] = mapped_column(Float, nullable=False)
    term: Mapped[str | None] = mapped_column(Text)
    evidence: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str | None] = mapped_column(Text, server_default=sa.text("'manual'"))
    created_at: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (Index("ix_sutuo_student", "student_id"),)


class ToolAudit(Base):
    """工具调用留痕（legacy）。"""

    __tablename__ = "tool_audit"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str | None] = mapped_column(Text)
    student_id: Mapped[str | None] = mapped_column(Text)
    tool_name: Mapped[str] = mapped_column(Text, nullable=False)
    params_json: Mapped[str | None] = mapped_column(Text)
    result_json: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[str | None] = mapped_column(Text)


# ---------------------------------------------------------------- 2. v2 新表

class User(Base):
    """登录账号（学生/教师/管理员统一表，契约 §1.1 / CR-05）。"""

    __tablename__ = "users"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    username: Mapped[str] = mapped_column(Text, nullable=False)
    password_hash: Mapped[str | None] = mapped_column(Text)
    display_name: Mapped[str | None] = mapped_column(Text)
    college: Mapped[str | None] = mapped_column(Text)
    student_id: Mapped[str | None] = mapped_column(Text)
    teacher_id: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa.text("'active'"), default="active")
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now()
    )
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (UniqueConstraint("username", name="uq_users_username"),)


class Teacher(Base):
    """教师档案（工作量/政策权限的挂靠对象）。"""

    __tablename__ = "teachers"

    teacher_id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    college: Mapped[str | None] = mapped_column(Text)
    unit: Mapped[str | None] = mapped_column(Text)
    role: Mapped[str | None] = mapped_column(Text)
    scope: Mapped[str | None] = mapped_column(Text, server_default=sa.text("'学院'"), default="学院")
    user_id: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str | None] = mapped_column(Text, server_default=sa.text("'active'"), default="active")


class GuidanceProject(Base):
    """指导项目/获奖记录（工作量计算的数据底座）。"""

    __tablename__ = "guidance_projects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    term: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    subcategory: Mapped[str | None] = mapped_column(Text)
    competition_type: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    level: Mapped[str | None] = mapped_column(Text)
    award: Mapped[str | None] = mapped_column(Text)
    ranking_mode: Mapped[str | None] = mapped_column(Text)
    work_key: Mapped[str] = mapped_column(Text, nullable=False)
    result_status: Mapped[str] = mapped_column(Text, nullable=False)
    student_team: Mapped[str | None] = mapped_column(Text)
    evidence: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str | None] = mapped_column(Text, server_default=sa.text("'seed'"), default="seed")
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now()
    )

    advisors: Mapped[list["GuidanceAdvisor"]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="GuidanceAdvisor.advisor_order",
        lazy="selectin",
    )

    __table_args__ = (
        Index("ix_guidance_projects_year_category_type", "year", "category", "competition_type"),
    )


class GuidanceAdvisor(Base):
    """项目-指导教师分配（比例合计 1、第一指导教师 ≥0.4 由工作量引擎校验）。"""

    __tablename__ = "guidance_advisors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("guidance_projects.id", ondelete="CASCADE"), nullable=False
    )
    teacher_id: Mapped[str] = mapped_column(
        Text, ForeignKey("teachers.teacher_id"), nullable=False
    )
    advisor_order: Mapped[int] = mapped_column(Integer, nullable=False)
    share: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False)
    is_first: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=sa.false(), default=False
    )

    project: Mapped[GuidanceProject] = relationship(back_populates="advisors")

    __table_args__ = (
        UniqueConstraint("project_id", "teacher_id", name="uq_guidance_advisors_project_teacher"),
        Index("ix_guidance_advisors_teacher_id", "teacher_id"),
    )


# ---------------------------------------------------------------- 政策平台（CR-02：SQL 归 B1，本文件只建模）

class PolicyDocument(Base):
    """政策文档（一份制度，如 2026 素拓办法）。"""

    __tablename__ = "policy_documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    pack: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    doc_no: Mapped[str | None] = mapped_column(Text)
    issuer: Mapped[str | None] = mapped_column(Text)
    effective_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa.text("'draft'"), default="draft")
    current_version_id: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("pack", "doc_no", name="uq_policy_documents_pack_doc_no"),
    )


class PolicyVersion(Base):
    """政策文档版本（draft → published → archived）。"""

    __tablename__ = "policy_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("policy_documents.id", ondelete="CASCADE"), nullable=False
    )
    version_label: Mapped[str] = mapped_column(Text, nullable=False)
    source_filename: Mapped[str | None] = mapped_column(Text)
    source_hash: Mapped[str | None] = mapped_column(Text)
    page_count: Mapped[int | None] = mapped_column(Integer)
    parsed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa.text("'draft'"), default="draft")
    parser_version: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        UniqueConstraint("document_id", "version_label", name="uq_policy_versions_document_version_label"),
    )


class PolicyClause(Base):
    """政策条款（检索/校验的最小单元）。"""

    __tablename__ = "policy_clauses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    version_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("policy_versions.id", ondelete="CASCADE"), nullable=False
    )
    clause_key: Mapped[str] = mapped_column(Text, nullable=False)
    article_no: Mapped[str | None] = mapped_column(Text)
    heading_path: Mapped[str | None] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    page_from: Mapped[int | None] = mapped_column(Integer)
    page_to: Mapped[int | None] = mapped_column(Integer)
    parent_id: Mapped[int | None] = mapped_column(Integer)
    clause_type: Mapped[str | None] = mapped_column(Text)
    order_index: Mapped[int | None] = mapped_column(Integer)
    tokens: Mapped[str | None] = mapped_column(Text)
    # CR-03：Vector(EMBED_DIM).with_variant(JSON, 'sqlite')，测试不启用向量
    embedding: Mapped[object | None] = mapped_column(embedding_type(), nullable=True)

    __table_args__ = (
        # 唯一约束本身即契约 §1.1 要求的 (version_id, clause_key) 索引
        UniqueConstraint("version_id", "clause_key", name="uq_policy_clauses_version_clause_key"),
        Index("ix_policy_clauses_version_id", "version_id"),
    )


class PolicyTable(Base):
    """政策表格（表头 + 行，JSON 保存）。"""

    __tablename__ = "policy_tables"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    version_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("policy_versions.id", ondelete="CASCADE"), nullable=False
    )
    table_id: Mapped[str] = mapped_column(Text, nullable=False)
    caption: Mapped[str | None] = mapped_column(Text)
    headers: Mapped[object | None] = mapped_column(JSON)
    rows: Mapped[object | None] = mapped_column(JSON)
    page: Mapped[int | None] = mapped_column(Integer)
    order_index: Mapped[int | None] = mapped_column(Integer)


class PolicyRelation(Base):
    """政策版本之间的关系（修订/替代/引用）。"""

    __tablename__ = "policy_relations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    from_version_id: Mapped[int | None] = mapped_column(Integer)
    to_version_id: Mapped[int | None] = mapped_column(Integer)
    relation_type: Mapped[str] = mapped_column(Text, nullable=False)
    note: Mapped[str | None] = mapped_column(Text)


class PolicyIngestJob(Base):
    """政策导入任务（异步解析/发布的进度记录）。"""

    __tablename__ = "policy_ingest_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[int | None] = mapped_column(Integer)
    version_id: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=sa.text("'pending'"), default="pending")
    log: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ---------------------------------------------------------------- 会话 / 运行 / 反馈 / 审计

class ChatSession(Base):
    """聊天会话（登录用户持久化；匿名不落库，CR-08）。"""

    __tablename__ = "chat_sessions"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    user_id: Mapped[str | None] = mapped_column(Text)
    role_context: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, server_default=func.now()
    )

    messages: Mapped[list["ChatMessage"]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="ChatMessage.created_at",
        lazy="selectin",
    )


class ChatMessage(Base):
    """聊天消息。"""

    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(
        Text, ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(Text, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    meta: Mapped[object | None] = mapped_column(JSON)
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now()
    )

    session: Mapped[ChatSession] = relationship(back_populates="messages")

    __table_args__ = (Index("ix_chat_messages_session_created", "session_id", "created_at"),)


class AgentRun(Base):
    """一次 Agent 运行的可观测记录（失败也写，契约 §4.2）。"""

    __tablename__ = "agent_runs"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    session_id: Mapped[str | None] = mapped_column(Text)
    # CR-08：登录运行写 user_id；匿名运行写 NULL（契约 §1.1 的 user_id TEXT NULL）。
    user_id: Mapped[str | None] = mapped_column(Text)
    request_id: Mapped[str] = mapped_column(Text, nullable=False)
    query: Mapped[str] = mapped_column(Text, nullable=False)
    intent: Mapped[str | None] = mapped_column(Text)
    plan: Mapped[object | None] = mapped_column(JSON)
    tool_calls: Mapped[object | None] = mapped_column(JSON)
    retrieval: Mapped[object | None] = mapped_column(JSON)
    answer: Mapped[str | None] = mapped_column(Text)
    citations: Mapped[object | None] = mapped_column(JSON)
    verify: Mapped[object | None] = mapped_column(JSON)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    tokens: Mapped[int | None] = mapped_column(Integer, server_default=sa.text("0"), default=0)
    cost: Mapped[Decimal | None] = mapped_column(
        Numeric(10, 4), server_default=sa.text("0"), default=Decimal("0")
    )
    used_llm: Mapped[bool | None] = mapped_column(
        Boolean, server_default=sa.false(), default=False
    )
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("request_id", name="uq_agent_runs_request_id"),
        Index("ix_agent_runs_created_at", "created_at"),
    )


class Feedback(Base):
    """用户对回答的反馈（rating 1~5）。"""

    __tablename__ = "feedback"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str | None] = mapped_column(Text)
    user_id: Mapped[str | None] = mapped_column(Text)
    rating: Mapped[int | None] = mapped_column(Integer)
    comment: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now()
    )

    __table_args__ = (Index("ix_feedback_run_id", "run_id"),)


class AuditLog(Base):
    """审计日志（发布/回滚/越权等写操作；CR-06 的 403 也写这里）。"""

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    actor_id: Mapped[str | None] = mapped_column(Text)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    target: Mapped[str | None] = mapped_column(Text)
    detail: Mapped[object | None] = mapped_column(JSON)
    ip: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now()
    )

    __table_args__ = (Index("ix_audit_log_created_at", "created_at"),)


# 旧表在 v2 的常用查询口径之外保持原样；这里集中导出，方便 B1/C2 import。
__all__ = [
    "Base",
    "EMBED_DIM",
    "PGVECTOR_AVAILABLE",
    "embedding_type",
    "Student",
    "Course",
    "SutuoRecord",
    "ToolAudit",
    "User",
    "Teacher",
    "GuidanceProject",
    "GuidanceAdvisor",
    "PolicyDocument",
    "PolicyVersion",
    "PolicyClause",
    "PolicyTable",
    "PolicyRelation",
    "PolicyIngestJob",
    "ChatSession",
    "ChatMessage",
    "AgentRun",
    "Feedback",
    "AuditLog",
]


class TrialAccess(Base):
    """平台演示账号与内部权限，学校身份另行绑定。"""
    __tablename__ = "trial_access"
    user_id: Mapped[str] = mapped_column(Text, ForeignKey("users.id"), primary_key=True)
    duty: Mapped[str] = mapped_column(Text, nullable=False)
    invite_digest: Mapped[str | None] = mapped_column(Text, unique=True)
    expires: Mapped[int] = mapped_column(Integer, nullable=False)
    session_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=sa.text("0"))


class WorkloadReview(Base):
    __tablename__ = "workload_reviews"
    project_id: Mapped[int] = mapped_column(ForeignKey("guidance_projects.id"), primary_key=True)
    occurred: Mapped[str] = mapped_column(Text)
    college: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(Text)
    confirmed: Mapped[list] = mapped_column(JSON)
    version: Mapped[int] = mapped_column(Integer)
    approved_key: Mapped[str | None] = mapped_column(Text, unique=True)
    quota_slot: Mapped[str | None] = mapped_column(Text, unique=True)


class Replacement(Base):
    __tablename__ = "claim_replacements"
    new_id: Mapped[int] = mapped_column(ForeignKey("workload_reviews.project_id"), primary_key=True)
    old_id: Mapped[int] = mapped_column(ForeignKey("workload_reviews.project_id"))
    reason: Mapped[str] = mapped_column(Text)


class ReportGrant(Base):
    __tablename__ = "report_grants"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    unit: Mapped[str] = mapped_column(Text, primary_key=True)
    form: Mapped[str] = mapped_column(Text, primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean)


class QualityMember(Base):
    __tablename__ = "quality_members"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    org: Mapped[str] = mapped_column(Text)
    campuses: Mapped[list] = mapped_column(JSON)


class QualityWeek(Base):
    __tablename__ = "quality_weeks"
    org: Mapped[str] = mapped_column(Text, primary_key=True)
    monday: Mapped[str] = mapped_column(Text, primary_key=True)
    assignments: Mapped[list] = mapped_column(JSON)
    author: Mapped[str] = mapped_column(ForeignKey("users.id"))


class QualityDuty(Base):
    __tablename__ = "quality_duties"
    org: Mapped[str] = mapped_column(Text, primary_key=True)
    starts: Mapped[str] = mapped_column(Text)
    ends: Mapped[str] = mapped_column(Text)
    slots: Mapped[list] = mapped_column(JSON)
    version: Mapped[int] = mapped_column(Integer)


class ModelBudget(Base):
    __tablename__ = "model_budget"
    month: Mapped[str] = mapped_column(Text, primary_key=True)
    reserved: Mapped[int] = mapped_column(Integer)
    minute: Mapped[int] = mapped_column(Integer)
    calls: Mapped[int] = mapped_column(Integer)


class ReportBatch(Base):
    __tablename__ = "report_batches"
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    unit: Mapped[str] = mapped_column(Text)
    form: Mapped[str] = mapped_column(Text)
    owner: Mapped[str] = mapped_column(ForeignKey("users.id"))
    state: Mapped[str] = mapped_column(Text)
    created: Mapped[str] = mapped_column(Text)
    submitted: Mapped[str | None] = mapped_column(Text)
    previous: Mapped[str | None] = mapped_column(Text)
    open_scope: Mapped[str | None] = mapped_column(Text, unique=True)
    items: Mapped[list] = mapped_column(JSON)
    original_owner: Mapped[str | None] = mapped_column(Text)
    replaces: Mapped[str | None] = mapped_column(Text)
    superseded_by: Mapped[str | None] = mapped_column(Text)
    correction_reason: Mapped[str | None] = mapped_column(Text)


class ReportItemLock(Base):
    __tablename__ = "report_item_locks"
    item_key: Mapped[str] = mapped_column(Text, primary_key=True)
    batch: Mapped[str] = mapped_column(ForeignKey("report_batches.id"))
