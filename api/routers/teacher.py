# -*- coding: utf-8 -*-
"""教师端端点（契约 §5.2 + CR-06 数据范围）。"""
from __future__ import annotations

import io
from datetime import datetime

from fastapi import APIRouter, Query, Request
from fastapi.responses import Response

from api import config, scope, services
from api.deps import TeacherUser, audit_forbidden, university_wide
from api.errors import ApiError
from api.schemas import ReplyRequest, ReviewRequest, SimulateRequest
from data_access import repository as repo

router = APIRouter(prefix="/api/teacher", tags=["teacher"])

CATEGORY_IDS = ("high_breakthrough", "high_excellent", "general")


def _resolve_workload_teacher(request: Request, user, teacher_id: str | None) -> str:
    """CR-06：判定能否查询该教师工作量，返回可查工号。

    判定逻辑**不再在路由里手写**，统一走 api/scope.py（唯一真相）：
    对话路径（agent/tools_registry._execute_teacher_workload）也调用同一个纯函数，
    避免"REST 严、对话松"这类两条路径各自漂移的越权（本轮 P0 就是这么出现的）。
    """
    decision = scope.decision_from_user(user, teacher_id)
    if decision.allowed:
        return decision.teacher_id

    # 拒绝：老师查别人 -> 403 + 审计（保持历史行为）；参数类问题用 422
    if decision.code == scope.DENY_CROSS_TEACHER:
        audit_forbidden(
            request, user,
            action="teacher.workload.deny",
            target=f"teacher_workload:{(teacher_id or '').strip()}",
            detail={
                "own_teacher_id": (user.teacher_id or "").strip(),
                "requested_teacher_id": (teacher_id or "").strip(),
                "reason": decision.code,
                "role": getattr(user, "role", ""),
                "scope": getattr(user, "scope", ""),
            },
            message=decision.message,
        )
    if decision.code == scope.DENY_NO_OWN_TEACHER_ID:
        raise ApiError(403, "FORBIDDEN", decision.message)
    raise ApiError(422, "VALIDATION_ERROR", decision.message)


def _check_category(category: str | None) -> str | None:
    if category and category not in CATEGORY_IDS:
        raise ApiError(422, "VALIDATION_ERROR",
                       f"category 非法：{category}（可选：{' / '.join(CATEGORY_IDS)}）")
    return category or None


@router.get("/overview")
def overview(user: TeacherUser) -> dict:
    return services.teacher_overview(user)


@router.get("/workload")
def workload(request: Request, user: TeacherUser,
             year: int | None = Query(default=None, ge=2000, le=2100),
             category: str | None = None,
             teacher_id: str | None = None) -> dict:
    year_value = int(year or datetime.now().year)
    target = _resolve_workload_teacher(request, user, teacher_id)
    return services.workload_query(target, year_value, _check_category(category))


@router.get("/workload/rules")
def workload_rules(user: TeacherUser) -> dict:
    return services.workload_rules()


@router.post("/workload/simulate")
def workload_simulate(body: SimulateRequest, user: TeacherUser) -> dict:
    return services.workload_simulate(body.model_dump())


@router.get("/workload/export.csv")
def workload_export(request: Request, user: TeacherUser,
                    year: int | None = Query(default=None, ge=2000, le=2100),
                    category: str | None = None,
                    teacher_id: str | None = None) -> Response:
    year_value = int(year or datetime.now().year)
    target = _resolve_workload_teacher(request, user, teacher_id)
    filename, data = services.workload_csv(target, year_value, _check_category(category))
    return Response(
        content=data,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _assert_review_scope(request: Request, user, rows: list[dict]) -> None:
    """CR-06 加固：逐行按 student_id 解析学生学院，缺学号/未知/非本院一律 fail-closed。"""
    if university_wide(user):
        return
    college = "" if user.scope == "本人" else (user.college or "").strip()
    allowed = {item["student_id"] for item in services.students_in_scope(user)}
    for index, row in enumerate(rows or []):
        if not isinstance(row, dict):
            audit_forbidden(
                request, user, action="teacher.review.deny",
                target="teacher_review",
                detail={"row_index": index, "reason": "invalid_row"},
                message="材料行格式错误，无法核对学院",
            )
        student_id = str(row.get("student_id") or row.get("学号") or "").strip()
        if not student_id or student_id not in allowed:
            audit_forbidden(
                request, user, action="teacher.review.deny",
                target=f"teacher_review:{student_id or 'missing'}",
                detail={"row_index": index, "student_id": student_id,
                        "teacher_college": college},
                message="无权审核该学生或缺少学号，无法核对学院范围",
            )


@router.post("/review")
def review(body: ReviewRequest, request: Request, user: TeacherUser) -> dict:
    """材料初审（CR-06：teacher 只能处理本学院的学生）。"""
    _assert_review_scope(request, user, body.rows)
    return services.teacher_review(body.rows, body.headers, user)


def _assert_reply_batch_scope(request: Request, user, batch: dict) -> None:
    """CR-06 / C2-01：teacher 只能对本人数据范围内的学生批量生成回复。

    - admin/全校：不限制；
    - 学院教师：batch.results 中每个 student_id 必须落在本学院（按学生档案 college 判定；
      教师 college 为空时 fail-closed，任何可识别学生都拒绝）；
    - 无法识别的 student_id 一律拒绝（越界写审计）。
    """
    if university_wide(user):
        return
    college = "" if user.scope == "本人" else (user.college or "").strip()
    allowed_students = {item["student_id"] for item in services.students_in_scope(user)}
    results = batch.get("results") if isinstance(batch, dict) else None
    for item in results or []:
        if not isinstance(item, dict):
            continue
        student_id = str(item.get("student_id") or "").strip()
        if not student_id or student_id in allowed_students:
            continue
        student = repo.get_student(student_id) or {}
        student_college = str(student.get("college") or "").strip()
        if college and student_college and student_college == college:
            continue
        audit_forbidden(
            request, user,
            action="teacher.replies.deny",
            target=f"teacher_replies:{student_id}",
            detail={
                "student_id": student_id,
                "student_college": student_college,
                "teacher_college": user.college,
            },
            message="无权为其他学院的学生生成审核回复",
        )


@router.post("/replies")
def replies(body: ReplyRequest, request: Request, user: TeacherUser) -> dict:
    _assert_reply_batch_scope(request, user, body.batch)
    reviewer = (body.reviewer or user.display_name or user.user_id).strip()
    return services.teacher_replies(body.batch, reviewer, body.only_failed)


@router.post("/summarize")
async def summarize(request: Request, user: TeacherUser) -> dict:
    """多文件综述：支持 multipart（files + title），也兼容 JSON {title}。"""
    content_type = request.headers.get("content-type", "")
    files: list[tuple[str, bytes]] = []
    title = "材料综述"
    if "multipart/form-data" in content_type:
        form = await request.form()
        title = str(form.get("title") or title).strip() or title
        total = 0
        uploads = form.getlist("files") or form.getlist("file")
        for upload in uploads:
            if not hasattr(upload, "read"):
                continue
            data = await upload.read()
            total += len(data)
            if total > config.upload_max_bytes():
                raise ApiError(413, "VALIDATION_ERROR", "上传文件总大小超过 20MB 上限")
            files.append((getattr(upload, "filename", "material") or "material", data))
    else:
        try:
            payload = await request.json()
        except Exception as exc:  # noqa: BLE001
            raise ApiError(422, "VALIDATION_ERROR", "请求体必须是 multipart 或 JSON") from exc
        title = str((payload or {}).get("title") or title).strip() or title
    return services.teacher_summarize(files, title)


@router.get("/rules")
def rules(user: TeacherUser, query: str = "") -> dict:
    return services.teacher_rules(query)