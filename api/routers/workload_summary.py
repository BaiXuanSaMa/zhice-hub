"""学院与校级统计及个人审批附表，均从仍有效的已审核成果取数。"""
import csv
from collections import defaultdict
from datetime import timedelta, timezone
from io import StringIO

from fastapi import APIRouter, Query, Response
from sqlalchemy import select

from api.deps import TeacherUser
from api.errors import ApiError
from api.routers.claims import identity
from data_access.repository import guidance_project_dict
from db import models as m
from db.session import session_scope
from teacher.approval_form import approval_pdf
from tools.workload_tool import query_teacher

router = APIRouter(prefix="/api/teacher/workload", tags=["teacher"])
P, R, A, T = m.GuidanceProject, m.WorkloadReview, m.GuidanceAdvisor, m.Teacher


def approved_projects():
    return select(P).join(R).where(P.source == "approved", R.state == "approved")


def last_college_moves(db, teacher_ids):
    moves = {}
    events = db.execute(select(m.User.teacher_id, m.AuditLog.detail, m.AuditLog.created_at)
        .join(m.AuditLog, m.AuditLog.target == m.User.id).where(
            m.User.teacher_id.in_(teacher_ids), m.AuditLog.action == "trial.move")
        .order_by(m.AuditLog.id))
    for tid, detail, stamp in events:
        if stamp and detail["before"]["college"] != detail["after"]["college"]:
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            moves[tid] = stamp.astimezone(timezone(timedelta(hours=8))).date().isoformat()
    return moves


def summary(db, user, year, college):
    if user.role == "admin":
        account = db.get(m.User, user.user_id)
        if not account or account.role != "admin" or account.status != "active":
            raise ApiError(403, "FORBIDDEN", "需要有效的校级管理员身份")
    else:
        if not identity(db, user) or (college is not None and college != user.college):
            raise ApiError(403, "FORBIDDEN", "需要该学院的审核权限")
        college = user.college

    query = approved_projects().where(P.year == year)
    if college is not None:
        members = select(T.teacher_id).where(T.college == college)
        query = query.where(P.advisors.any(A.teacher_id.in_(members)))
    by_teacher = defaultdict(list)
    occurred_dates = {}
    for project, occurred in db.execute(query.add_columns(R.occurred).order_by(P.id)):
        data = guidance_project_dict(project)
        occurred_dates[project.id] = occurred
        for advisor in project.advisors:
            by_teacher[advisor.teacher_id].append(data)

    # 只读本年度涉及的档案。未知学院在校级统计中单列，学院端不予展示。
    profiles = dict(db.execute(select(T.teacher_id, T.college).where(
        T.teacher_id.in_(by_teacher))).all())
    moves = last_college_moves(db, by_teacher)
    teachers, colleges = [], []
    college_ids = defaultdict(set)
    college_points = defaultdict(list)
    all_ids = set()
    for tid, projects in sorted(by_teacher.items()):
        home = profiles.get(tid)
        if college is not None and home != college:
            continue
        result = query_teacher(tid, year, projects=projects, include_excluded=False)
        attributed = defaultdict(list)
        for row in result["rows"]:
            occurred = occurred_dates[row["project_id"]]
            destination = None if tid in moves and occurred <= moves[tid] else home
            if college is None or destination == college:
                attributed[destination].append(row)
        for destination, rows in attributed.items():
            ids = {row["project_id"] for row in rows}
            points = round(sum(row["points"] for row in rows), 2)
            teachers.append(dict(college=destination, teacher_id=tid, projects=len(ids), points=points))
            college_ids[destination].update(ids)
            college_points[destination].append(points)
            all_ids.update(ids)
    for home in sorted(college_ids, key=lambda name: name or ""):
        colleges.append(dict(college=home, projects=len(college_ids[home]),
                             points=round(sum(college_points[home]), 2)))
    return dict(year=year, scope=college or "全校", projects=len(all_ids),
                points=round(sum(row["points"] for row in colleges), 2),
                colleges=colleges, teachers=teachers)


@router.get("/summary")
def annual_summary(user: TeacherUser, year: int = Query(ge=2024, le=2100), college: str | None = None):
    with session_scope() as db:
        return summary(db, user, year, college)


@router.get("/summary.csv")
def export_summary(user: TeacherUser, year: int = Query(ge=2024, le=2100), college: str | None = None):
    with session_scope() as db:
        data = summary(db, user, year, college)
    buffer = StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(["年度", "统计层级", "学院或范围", "教师编号", "去重成果数", "分值"])

    def safe(value):
        text = value or ""
        return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text

    writer.writerow([year, "合计", safe(data["scope"]), "", data["projects"], data["points"]])
    for level, rows in (("学院", data["colleges"]), ("教师", data["teachers"])):
        for row in rows:
            writer.writerow([year, level, safe(row["college"] or "学院待核"),
                             safe(row.get("teacher_id")), row["projects"], row["points"]])
    return Response(("\ufeff" + buffer.getvalue()).encode(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="workload-summary-{year}.csv"',
                             "Cache-Control": "no-store"})


@router.get("/approval/{pid}.pdf")
def personal_approval(pid: int, user: TeacherUser):
    with session_scope() as db:
        identity(db, user)
        project = db.scalar(approved_projects().where(P.id == pid, P.advisors.any(
            A.teacher_id == user.teacher_id)))
        if not project:
            raise ApiError(404, "NOT_FOUND", "未找到本人有效的已审核成果")
        review = db.get(R, pid)
        projects = db.scalars(approved_projects().where(P.year == project.year, P.advisors.any(
            A.teacher_id == user.teacher_id)))
        result = query_teacher(user.teacher_id, project.year, include_excluded=False,
                               projects=[guidance_project_dict(p) for p in projects])
        row = next((r for r in result["rows"] if r["project_id"] == pid), None)
        if not row:
            raise ApiError(409, "NOT_COUNTED", "该成果未计入本年度个人工作量")
        moved = last_college_moves(db, [user.teacher_id]).get(user.teacher_id)
        college = "学院待核" if moved and review.occurred <= moved else user.college
        fields = dict(college=college, title=project.title, teacher_id=user.teacher_id,
                      occurred=review.occurred, work_key=project.work_key, base=row["base_points"],
                      percent=round(row["share"] * 100), points=row["points"])
    try:
        pdf = approval_pdf(**fields)
    except (OSError, ValueError) as error:
        raise ApiError(409, "TEMPLATE_UNAVAILABLE", "请检查 APPROVAL_FONT 与已安装的中文字体") from error
    return Response(pdf, media_type="application/pdf", headers={
        "Cache-Control": "no-store", "Content-Disposition": f'attachment; filename="approval-{pid}.pdf"'})

