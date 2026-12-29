# -*- coding: utf-8 -*-
"""数据访问层：所有业务查询集中在这里，上层（工具 / 智能体 / API）不直接写 SQL。

v2.0（C1）迁移说明：
- 底层由手写 SQLite SQL 迁移到 SQLAlchemy 2.0（SQLite 本地 / Postgres 生产共用同一套代码）；
- **旧函数签名与返回结构保持不变**：upsert_student / save_courses / get_student / list_students /
  get_courses / credits_summary / add_sutuo_record / delete_sutuo_record / get_sutuo_records /
  log_tool_call / recent_tool_calls；query_all/query_one/execute 仍从 data_access.db 可用（兼容层）。
- 新增 teachers / guidance_projects / guidance_advisors / chat_sessions / chat_messages /
  agent_runs / feedback / audit_log 的通用 CRUD（契约 §1.2）。
- CR-02：policy_* 六张表的读写 SQL 由 B1 的 policy/store.py 独占，本模块**不提供**任何 policy CRUD 函数。
- 写操作一个函数一个事务（session_scope）；时间字段统一输出 ISO-8601 UTC 字符串（§10 N-05）。
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

import sqlalchemy as sa
from sqlalchemy import delete, select

from data_access.db import execute, query_all, query_one  # noqa: F401 - 兼容旧导入路径
from db import models as m
from db.session import session_scope

__all__ = [
    # 旧接口（签名/返回结构保持不变）
    "upsert_student", "save_courses", "get_student", "list_students",
    "list_students_in_college", "get_courses",
    "credits_summary", "add_sutuo_record", "delete_sutuo_record", "get_sutuo_records",
    "sutuo_records_for_students",
    "log_tool_call", "recent_tool_calls",
    # SQLite 兼容层（from data_access.db 可用，此处保留旧导入路径）
    "query_all", "query_one", "execute",
    # 教师 / 指导项目
    "list_teachers", "get_teacher", "upsert_teacher",
    "list_guidance_projects", "save_guidance_project",
    # 会话 / 运行 / 反馈 / 审计（CR-02 通用 CRUD）
    "upsert_chat_session", "get_chat_session", "list_chat_sessions",
    "add_chat_message", "get_chat_messages",
    "save_agent_run", "recent_agent_runs",
    "save_feedback", "write_audit", "recent_audit_log",
]


# ---------------------------------------------------------------- 内部小工具

def _row_dict(obj: Any) -> dict:
    """ORM 对象 -> {列名: 值}（不改动字段名/类型，legacy 表保持原样）。"""
    return {attr.key: getattr(obj, attr.key) for attr in sa.inspect(obj).mapper.column_attrs}


def _iso(value: Any) -> Any:
    """datetime -> ISO-8601 UTC（SQLite 读出来是 naive，按 UTC 解释；契约 §10 N-05）。"""
    if value is None or not isinstance(value, datetime):
        return value
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _float(value: Any) -> float | None:
    if value is None:
        return None
    return float(value)


def _new_dict(obj: Any) -> dict:
    """v2 表通用的 dict 化：datetime 转 ISO 字符串，Decimal 转 float，便于 JSON 输出。"""
    data = _row_dict(obj)
    for key, value in list(data.items()):
        if isinstance(value, datetime):
            data[key] = _iso(value)
        elif isinstance(value, Decimal):
            data[key] = _float(value)
    return data


def _json_input(value: Any) -> Any:
    """写入 JSON 列：dict/list 原样；'{{...}}' 字符串尝试解析，避免二次编码。"""
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return value
    return value


def _legacy_json_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value if value is not None else {}, ensure_ascii=False)


def _local_now_text() -> str:
    """legacy 表时间戳口径：**UTC** 'YYYY-MM-DD HH:MM:SS'。

    历史实现用 datetime.now()（服务器本地时区），导致同一张表里混着两种时区口径：
    容器里是 UTC、答辩本机是 UTC+8，排序与"最近 N 条"都会错位。这里统一改 UTC，
    并保留 legacy 的 naive 文本格式（旧库字段类型不变，只改写入值的时区）。
    """
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


# ================================================================ 旧接口（签名不变）

# 学生档案字段的默认值（新建行时使用）。已存在的行只在"入参确实带了该键"时才覆盖，
# 否则保留库中原值——否则一份不含学院列的成绩单就会把学院/专业/年级洗成空。
_STUDENT_DEFAULTS = {
    "name": "",
    "college": "",
    "major": "",
    "grade": 0,
    "edu_type": "本科",
    "completed_semesters": 0,
    "total_credits": 0.0,
    "failed_courses": 0,
    "thesis_passed": 0,
}


def _student_field(key: str, value: Any) -> Any:
    """单字段归一（类型按 legacy 表口径：整数/浮点/整型布尔）。"""
    if key in ("grade", "completed_semesters", "failed_courses"):
        return int(value or 0)
    if key == "total_credits":
        return float(value or 0)
    if key == "thesis_passed":
        return int(bool(value))
    return "" if value is None else value


def upsert_student(profile: dict) -> None:
    """写入或更新学生基础信息（教务导入 / 手工录入都走这里）。

    语义（本轮修正）：**缺键不覆盖**。
        - 新行：缺的字段取 _STUDENT_DEFAULTS；
        - 已有行：只覆盖入参里真实出现且非 None 的键，其余保留库中原值。
    这样"上传一份只有学号+课程的成绩单"不会再清空学院、专业、年级。
    """
    student_id = str(profile["student_id"])
    present = {
        key: profile[key]
        for key in _STUDENT_DEFAULTS
        if key in profile and profile[key] is not None
    }
    with session_scope() as s:
        row = s.get(m.Student, student_id)
        if row is None:
            fields = {
                key: _student_field(key, present.get(key, default))
                for key, default in _STUDENT_DEFAULTS.items()
            }
            row = m.Student(student_id=student_id, **fields)
            s.add(row)
        else:
            for key, value in present.items():
                setattr(row, key, _student_field(key, value))
        row.updated_at = _local_now_text()


def save_courses(student_id: str, courses: list[dict]) -> int:
    """覆盖式保存某学生的成绩单，返回**实际写入**的条数。

    旧实现在去重后仍返回 len(courses)，导入重复行时摘要里的课程数会比库里多，
    与 credits_summary() 的 course_count 对不上。这里返回去重后的真实条数。
    """
    unique: dict[tuple, dict] = {}
    for c in courses:
        unique[(c.get("term", ""), c.get("course_code", ""), c.get("course_name", ""))] = c
    with session_scope() as s:
        s.execute(delete(m.Course).where(m.Course.student_id == student_id))
        for c in unique.values():
            s.add(m.Course(
                student_id=student_id,
                term=c.get("term", ""),
                course_code=c.get("course_code", ""),
                course_name=c.get("course_name", ""),
                credit=float(c.get("credit") or 0),
                score=c.get("score"),
                course_type=c.get("course_type", ""),
                passed=1 if c.get("passed", True) else 0,
            ))
    return len(unique)


def get_student(student_id: str) -> dict | None:
    with session_scope() as s:
        row = s.get(m.Student, student_id)
        return _row_dict(row) if row is not None else None


def list_students() -> list[dict]:
    with session_scope() as s:
        rows = s.execute(select(m.Student).order_by(m.Student.student_id)).scalars().all()
        return [_row_dict(row) for row in rows]


def get_courses(student_id: str) -> list[dict]:
    with session_scope() as s:
        rows = s.execute(
            select(m.Course)
            .where(m.Course.student_id == student_id)
            .order_by(m.Course.term, m.Course.course_name)
        ).scalars().all()
        return [_row_dict(row) for row in rows]


def credits_summary(student_id: str) -> dict:
    """按"已通过的课程"重新汇总学分，避免直接信任导入表里的合计。"""
    passed_case = sa.case((m.Course.passed == 1, m.Course.credit), else_=0)
    failed_case = sa.case((m.Course.passed == 0, 1), else_=0)
    stmt = select(
        sa.func.count().label("total"),
        sa.func.coalesce(sa.func.sum(passed_case), 0).label("passed_credits"),
        sa.func.coalesce(sa.func.sum(failed_case), 0).label("failed_count"),
    ).where(m.Course.student_id == student_id)
    with session_scope() as s:
        row = s.execute(stmt).one()
    return {
        "course_count": int(row.total or 0),
        "passed_credits": round(float(row.passed_credits or 0), 2),
        "failed_count": int(row.failed_count or 0),
    }


def add_sutuo_record(record: dict) -> int:
    with session_scope() as s:
        row = m.SutuoRecord(
            student_id=record["student_id"],
            item_id=record["item_id"],
            module=record["module"],
            params_json=_legacy_json_text(record.get("params", {})),
            credits=float(record["credits"]),
            term=record.get("term", ""),
            evidence=record.get("evidence", ""),
            source=record.get("source", "manual"),
            created_at=_local_now_text(),
        )
        s.add(row)
        s.flush()
        return int(row.id)


def delete_sutuo_record(record_id: int) -> None:
    with session_scope() as s:
        s.execute(delete(m.SutuoRecord).where(m.SutuoRecord.id == record_id))


def list_students_in_college(college: str) -> list[dict]:
    """按学院下推过滤（教师端数据范围用）。

    旧实现先 list_students() 把全校读进内存，再在 API 层用 Python 过滤；
    "本院"这个条件应该由数据库执行。college 为空时返回空列表（fail-closed）。
    """
    name = (college or "").strip()
    if not name:
        return []
    with session_scope() as s:
        rows = s.execute(
            select(m.Student)
            .where(m.Student.college == name)
            .order_by(m.Student.student_id)
        ).scalars().all()
        return [_row_dict(row) for row in rows]


def get_sutuo_records(student_id: str) -> list[dict]:
    with session_scope() as s:
        rows = s.execute(
            select(m.SutuoRecord)
            .where(m.SutuoRecord.student_id == student_id)
            .order_by(m.SutuoRecord.id)
        ).scalars().all()
        records = [_row_dict(row) for row in rows]
    for r in records:
        try:
            r["params"] = json.loads(r.get("params_json") or "{}")
        except (TypeError, ValueError):
            r["params"] = {}
    return records


def sutuo_records_for_students(student_ids: list[str]) -> dict[str, list[dict]]:
    """一次批量取多个学生的素拓记录：{student_id: [记录]}（教师端班级概况用）。

    替代"每个学生一次事务"的 N+1 查询；没有记录的学生返回空列表而不是缺键。
    """
    ids = [str(sid) for sid in (student_ids or []) if sid]
    out: dict[str, list[dict]] = {sid: [] for sid in ids}
    if not ids:
        return out
    with session_scope() as s:
        rows = s.execute(
            select(m.SutuoRecord)
            .where(m.SutuoRecord.student_id.in_(ids))
            .order_by(m.SutuoRecord.id)
        ).scalars().all()
        records = [_row_dict(row) for row in rows]
    for r in records:
        try:
            r["params"] = json.loads(r.get("params_json") or "{}")
        except (TypeError, ValueError):
            r["params"] = {}
        out.setdefault(r["student_id"], []).append(r)
    return out


def log_tool_call(session_id: str, student_id: str, tool_name: str,
                  params: dict, result: dict) -> None:
    """工具调用留痕：答辩演示时可直接展示"真的执行了"。"""
    with session_scope() as s:
        s.add(m.ToolAudit(
            session_id=session_id or "",
            student_id=student_id or "",
            tool_name=tool_name,
            params_json=json.dumps(params, ensure_ascii=False),
            result_json=json.dumps(result, ensure_ascii=False),
            created_at=_local_now_text(),
        ))


def recent_tool_calls(limit: int = 20) -> list[dict]:
    with session_scope() as s:
        rows = s.execute(
            select(m.ToolAudit).order_by(m.ToolAudit.id.desc()).limit(int(limit))
        ).scalars().all()
        return [_row_dict(row) for row in rows]


# ================================================================ 教师

def list_teachers() -> list[dict]:
    with session_scope() as s:
        rows = s.execute(select(m.Teacher).order_by(m.Teacher.teacher_id)).scalars().all()
        return [_row_dict(row) for row in rows]


def get_teacher(teacher_id: str) -> dict | None:
    with session_scope() as s:
        row = s.get(m.Teacher, teacher_id)
        return _row_dict(row) if row is not None else None


def upsert_teacher(teacher: dict) -> None:
    """写入/更新教师档案（teacher_id 为业务主键）。"""
    teacher_id = str(teacher["teacher_id"])
    fields = {
        "name": teacher.get("name", ""),
        "college": teacher.get("college"),
        "unit": teacher.get("unit"),
        "role": teacher.get("role"),
        "scope": teacher.get("scope") or "学院",
        "user_id": teacher.get("user_id"),
        "status": teacher.get("status") or "active",
    }
    with session_scope() as s:
        row = s.get(m.Teacher, teacher_id)
        if row is None:
            s.add(m.Teacher(teacher_id=teacher_id, **fields))
        else:
            for key, value in fields.items():
                setattr(row, key, value)


# ================================================================ 指导项目 / 分配

def _advisor_payload(advisor: dict, index: int) -> dict:
    raw_id = advisor.get("teacher_id") or advisor.get("teacher")
    if not raw_id:
        raise ValueError(f"指导分配第 {index} 条缺少 teacher_id")
    order = advisor.get("advisor_order")
    if order is None:
        order = advisor.get("order")
    if order is None:
        order = index
    share = advisor.get("share")
    if share is None:
        raise ValueError(f"指导分配 {raw_id} 缺少 share（比例）")
    return {
        "teacher_id": str(raw_id),
        "advisor_order": int(order),
        "share": Decimal(str(share)),
        "is_first": bool(advisor.get("is_first", int(order) == 1)),
    }


def _advisor_payloads(project: dict) -> list[dict]:
    raw = project.get("advisors")
    if raw is None:
        raw = project.get("teachers")
    return [_advisor_payload(a, i + 1) for i, a in enumerate(raw or [])]


def save_guidance_project(project: dict) -> int:
    """新建或更新指导项目（含指导教师分配），返回 project.id。

    幂等口径：显式带 `id` 按主键更新；否则按 (`year`, `work_key`) 更新已有记录，
    不存在才插入——种子数据可重复导入。advisors 整体覆盖（先清空再写）。
    """
    required = ("year", "category", "competition_type", "title", "work_key", "result_status")
    missing = [key for key in required if project.get(key) in (None, "")]
    if missing:
        raise ValueError("save_guidance_project 缺少必填字段：" + ", ".join(missing))

    student_team = project.get("student_team")
    if isinstance(student_team, (list, dict)):
        student_team = json.dumps(student_team, ensure_ascii=False)

    advisors = _advisor_payloads(project)
    fields = {
        "year": int(project["year"]),
        "term": project.get("term"),
        "category": project["category"],
        "subcategory": project.get("subcategory"),
        "competition_type": project["competition_type"],
        "title": project["title"],
        "level": project.get("level"),
        "award": project.get("award"),
        "ranking_mode": project.get("ranking_mode"),
        "work_key": project["work_key"],
        "result_status": project["result_status"],
        "student_team": student_team,
        "evidence": project.get("evidence"),
        "source": project.get("source") or "seed",
    }
    with session_scope() as s:
        row = None
        if project.get("id") is not None:
            row = s.get(m.GuidanceProject, int(project["id"]))
        if row is None:
            row = s.execute(
                select(m.GuidanceProject).where(
                    m.GuidanceProject.year == fields["year"],
                    m.GuidanceProject.work_key == fields["work_key"],
                )
            ).scalars().first()
        if row is None:
            row = m.GuidanceProject(**fields)
            s.add(row)
        else:
            for key, value in fields.items():
                setattr(row, key, value)
        s.flush()
        # 先落老分配的删除，再插新分配：避免同事务内 (project_id, teacher_id)
        # 唯一约束在 INSERT 先于 DELETE 执行时被误触发。
        row.advisors.clear()
        s.flush()
        for advisor in advisors:
            row.advisors.append(m.GuidanceAdvisor(
                teacher_id=advisor["teacher_id"],
                advisor_order=advisor["advisor_order"],
                share=advisor["share"],
                is_first=advisor["is_first"],
            ))
        s.flush()
        return int(row.id)


def _advisor_dict(advisor: m.GuidanceAdvisor) -> dict:
    return {
        "id": advisor.id,
        "project_id": advisor.project_id,
        "teacher_id": advisor.teacher_id,
        "order": advisor.advisor_order,
        "advisor_order": advisor.advisor_order,
        "share": _float(advisor.share),
        "is_first": bool(advisor.is_first),
    }


def guidance_project_dict(project: m.GuidanceProject) -> dict:
    data = _new_dict(project)
    data["advisors"] = [_advisor_dict(a) for a in sorted(
        project.advisors, key=lambda item: item.advisor_order
    )]
    return data


def list_guidance_projects(year: int | None = None,
                           teacher_id: str | None = None) -> list[dict]:
    """列出指导项目（含 advisors 列表）；可按年份/指导教师过滤（契约 §1.2）。"""
    stmt = select(m.GuidanceProject)
    if year is not None:
        stmt = stmt.where(m.GuidanceProject.year == int(year))
    if teacher_id:
        stmt = stmt.join(
            m.GuidanceAdvisor,
            m.GuidanceAdvisor.project_id == m.GuidanceProject.id,
        ).where(m.GuidanceAdvisor.teacher_id == str(teacher_id))
    stmt = stmt.order_by(m.GuidanceProject.year, m.GuidanceProject.id)
    with session_scope() as s:
        rows = s.execute(stmt).scalars().unique().all()
        return [guidance_project_dict(row) for row in rows]


# ================================================================ 聊天会话（CR-08：匿名不落库，由 C2 控制）

def upsert_chat_session(session: dict) -> None:
    """新建/更新会话（id 为业务主键）。"""
    session_id = str(session["id"])
    with session_scope() as s:
        row = s.get(m.ChatSession, session_id)
        if row is None:
            s.add(m.ChatSession(
                id=session_id,
                user_id=session.get("user_id"),
                role_context=session.get("role_context"),
            ))
        else:
            if "user_id" in session:
                row.user_id = session.get("user_id")
            if "role_context" in session:
                row.role_context = session.get("role_context")
            row.updated_at = datetime.now(timezone.utc)


def get_chat_session(session_id: str) -> dict | None:
    with session_scope() as s:
        row = s.get(m.ChatSession, session_id)
        return _new_dict(row) if row is not None else None


def list_chat_sessions(user_id: str | None = None, limit: int = 50) -> list[dict]:
    stmt = select(m.ChatSession)
    if user_id:
        stmt = stmt.where(m.ChatSession.user_id == str(user_id))
    stmt = stmt.order_by(m.ChatSession.updated_at.desc()).limit(int(limit))
    with session_scope() as s:
        rows = s.execute(stmt).scalars().all()
        return [_new_dict(row) for row in rows]


def add_chat_message(message: dict) -> int:
    """追加一条消息，并在同一事务内刷新会话 updated_at。"""
    session_id = str(message["session_id"])
    fields = {
        "session_id": session_id,
        "role": message["role"],
        "content": message["content"],
        "meta": _json_input(message.get("meta")),
    }
    if message.get("created_at") is not None:
        fields["created_at"] = message["created_at"]
    with session_scope() as s:
        row = m.ChatMessage(**fields)
        s.add(row)
        chat = s.get(m.ChatSession, session_id)
        if chat is not None:
            chat.updated_at = datetime.now(timezone.utc)
        s.flush()
        return int(row.id)


def get_chat_messages(session_id: str, limit: int = 200) -> list[dict]:
    """按时间正序返回最近 limit 条消息。"""
    stmt = (
        select(m.ChatMessage)
        .where(m.ChatMessage.session_id == session_id)
        .order_by(m.ChatMessage.id.desc())
        .limit(int(limit))
    )
    with session_scope() as s:
        rows = list(s.execute(stmt).scalars().all())
    rows.reverse()
    return [_new_dict(row) for row in rows]


# ================================================================ Agent 运行记录

_RUN_JSON_FIELDS = ("plan", "tool_calls", "retrieval", "citations", "verify")


def save_agent_run(run: dict) -> str:
    """保存一次 Agent 运行（成功/失败都写）；返回 run_id。

    user_id 透传（契约 §1.1 / CR-08）：登录运行写 users.id，匿名运行写 NULL。
    """
    run_id = str(run.get("id") or run.get("run_id") or uuid.uuid4().hex)
    fields = {
        "id": run_id,
        "session_id": run.get("session_id"),
        "user_id": run.get("user_id"),
        "request_id": str(run.get("request_id") or run_id),
        "query": run.get("query", ""),
        "intent": run.get("intent"),
        "answer": run.get("answer"),
        "latency_ms": int(run["latency_ms"]) if run.get("latency_ms") is not None else None,
        "tokens": int(run.get("tokens") or 0),
        "cost": Decimal(str(run.get("cost") or 0)),
        "used_llm": bool(run.get("used_llm")),
        "created_at": run.get("created_at") or datetime.now(timezone.utc),
    }
    for name in _RUN_JSON_FIELDS:
        fields[name] = _json_input(run.get(name))
    with session_scope() as s:
        s.add(m.AgentRun(**fields))
    return run_id


def _run_dict(run: m.AgentRun) -> dict:
    """ORM 行 -> dict（含 user_id：登录有值、匿名 NULL）。"""
    data = _new_dict(run)
    for name in _RUN_JSON_FIELDS:
        data[name] = _json_input(data.get(name))
    return data


def recent_agent_runs(limit: int = 20) -> list[dict]:
    with session_scope() as s:
        rows = s.execute(
            select(m.AgentRun).order_by(m.AgentRun.created_at.desc()).limit(int(limit))
        ).scalars().all()
        return [_run_dict(row) for row in rows]


# ================================================================ 反馈 / 审计

def save_feedback(run_id: str | dict, rating: int | None = None,
                  comment: str | None = None, user_id: str | None = None) -> int:
    """保存用户反馈；也接受单个 payload dict（{`run_id`, `rating`, `comment`, `user_id`}）。"""
    if isinstance(run_id, dict):
        payload = run_id
        run_id = payload.get("run_id") or ""
        rating = payload.get("rating", rating)
        comment = payload.get("comment", comment)
        user_id = payload.get("user_id", user_id)
    with session_scope() as s:
        row = m.Feedback(
            run_id=run_id or None,
            user_id=user_id,
            rating=int(rating) if rating is not None else None,
            comment=comment,
        )
        s.add(row)
        s.flush()
        return int(row.id)


def write_audit(actor_id: str | dict | None = None, action: str = "",
                target: str | None = None, detail: dict | None = None,
                ip: str | None = None) -> int:
    """写审计日志；也接受单个 payload dict（{`actor_id`/`actor`, `action`, `target`, `detail`, `ip`}）。"""
    if isinstance(actor_id, dict):
        payload = actor_id
        actor_id = payload.get("actor_id") or payload.get("actor")
        action = payload.get("action", action)
        target = payload.get("target", target)
        detail = payload.get("detail", detail)
        ip = payload.get("ip", ip)
    if not action:
        raise ValueError("write_audit 缺少 action")
    with session_scope() as s:
        row = m.AuditLog(
            actor_id=actor_id,
            action=action,
            target=target,
            detail=_json_input(detail),
            ip=ip,
        )
        s.add(row)
        s.flush()
        return int(row.id)


def recent_audit_log(limit: int = 50) -> list[dict]:
    with session_scope() as s:
        rows = s.execute(
            select(m.AuditLog).order_by(m.AuditLog.created_at.desc()).limit(int(limit))
        ).scalars().all()
        return [_new_dict(row) for row in rows]
