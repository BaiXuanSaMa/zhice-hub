"""按组织隔离的试用排班，预览不保存，确认时重算并核对。"""
from collections import Counter
from base64 import b64encode
from datetime import date, timedelta
from hashlib import sha256
import json
from typing import Literal

from fastapi import APIRouter, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from api import config
from api.deps import StudentUser
from api.errors import ApiError
from db import models as m
from db.session import session_scope
from tools.quality_materials import process_materials

router = APIRouter(prefix="/api/student/quality", tags=["student"])
Q = m.QualityMember
W = m.QualityWeek
D = m.QualityDuty


class Task(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=80)
    campus: str = Field(min_length=1, max_length=20)
    campus_only: bool = Field(default=False, strict=True)
    avoid_college: str | None = Field(default=None, min_length=2, max_length=60)


class Schedule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    monday: date
    tasks: list[Task] = Field(min_length=1, max_length=100)
    confirm: list[str] | None = Field(default=None, max_length=100)
    preview_token: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    compare_monday: date | None = None


class DutySlot(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    weekday: int = Field(ge=1, le=7, strict=True)
    period: Literal["一二节", "三四节", "五六节", "七八节"]
    campus: str = Field(min_length=1, max_length=20)
    account: str = Field(pattern=r"^[a-zA-Z0-9_-]{3,40}$")


class DutySchedule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    starts: date
    ends: date
    version: int = Field(ge=0, strict=True)
    slots: list[DutySlot] = Field(max_length=300)


def membership(db, user):
    member = db.get(Q, user.user_id)
    grant = db.get(m.TrialAccess, user.user_id)
    account = db.get(m.User, user.user_id)
    if not (member and grant and grant.duty in ("member", "leader") and account
            and account.role == "student" and account.status == "active"
            and account.student_id and account.student_id == user.student_id):
        return None
    return member.org, grant.duty == "leader", account.username


def require_leader(db, user):
    access = membership(db, user)
    if not access or not access[1]:
        raise ApiError(403, "FORBIDDEN", "仅组织负责人可办理此操作")
    return access[0]


def active_members(db, org):
    return {name: (campuses, college) for name, campuses, college in db.execute(
        select(m.User.username, Q.campuses, m.User.college).select_from(m.User)
        .join(Q).join(m.TrialAccess, m.User.id == m.TrialAccess.user_id).where(
            Q.org == org, m.TrialAccess.duty == "member",
            m.User.role == "student", m.User.status == "active"))}


@router.get("/duty")
def fixed_duty(user: StudentUser):
    with session_scope() as db:
        access = membership(db, user)
        if not access:
            raise ApiError(403, "FORBIDDEN", "需要当前质检组织身份")
        org, leader, name = access
        roster = db.get(D, org)
        if not roster:
            return {"version": 0, "slots": []}
        members = active_members(db, org)
        return dict(version=roster.version, starts=roster.starts, ends=roster.ends,
                    slots=[slot for slot in roster.slots if (leader or slot["account"] == name)
                           and (leader or slot["account"] in members)])


@router.put("/duty")
def save_duty(body: DutySchedule, user: StudentUser):
    conflict = ApiError(409, "CHANGED", "值班表已变化，请刷新后再编辑")
    try:
        with session_scope() as db:
            org = require_leader(db, user)
            if body.ends < body.starts:
                raise ApiError(422, "DATE", "值班结束日期须在开始日期之后")
            keys = {(slot.weekday, slot.period, slot.account) for slot in body.slots}
            if len(keys) != len(body.slots):
                raise ApiError(422, "DUPLICATE", "同一成员在同一节次只能安排一次")
            members = active_members(db, org)
            if any(slot.account not in members or slot.campus not in members[slot.account][0] for slot in body.slots):
                raise ApiError(422, "MEMBER", "请核对在岗成员和可值班校区")
            values = dict(starts=body.starts.isoformat(), ends=body.ends.isoformat(),
                          slots=[slot.model_dump() for slot in body.slots], version=body.version+1)
            if not body.version:
                db.add(D(org=org, **values))
            elif db.execute(update(D).where(D.org == org, D.version == body.version).values(**values)).rowcount != 1:
                raise conflict
            db.add(m.AuditLog(actor_id=user.user_id, action="quality.duty_save", target=org,
                              detail=dict(version=values["version"], slots=len(body.slots))))
            return values
    except IntegrityError:
        raise conflict from None


@router.post("/materials")
def material_preview(operation: Literal["split", "merge"], files: list[UploadFile],
                     user: StudentUser, response: Response):
    with session_scope() as db:
        require_leader(db, user)
    if (operation == "split" and len(files) != 1) or not 1 <= len(files) <= 4:
        raise ApiError(422, "FILES", "拆分需要一份材料，合并最多四份")
    limit = min(config.upload_max_bytes(), 8 * 1024**2)
    inputs = []
    for file in files:
        data = file.file.read(limit+1)
        if len(data) > limit:
            raise ApiError(413, "SIZE", "材料总大小超过预检上限")
        limit -= len(data)
        inputs.append((file.filename or "", data))
    try:
        preview, content = process_materials(operation, inputs)
    except ValueError as error:
        raise ApiError(422, "MATERIAL", str(error)) from None
    except Exception:
        raise ApiError(422, "MATERIAL", "无法读取材料，请检查工作簿结构") from None
    response.headers["Cache-Control"] = "no-store"
    return dict(preview=preview, extension="zip" if operation == "split" else "xlsx",
                content=b64encode(content).decode("ascii"))


@router.get("")
def history(user: StudentUser):
    with session_scope() as db:
        access = membership(db, user)
        if not access:
            return {"allowed": False}
        org, leader, name = access
        rows = db.scalars(select(W).where(W.org == org).order_by(W.monday.desc()))
        return {"allowed": True, "leader": leader, "org": org,
                "items": [dict(**task, monday=row.monday) for row in rows for task in row.assignments
                          if leader or task["account"] == name]}


def assign(tasks, members, past, monday):
    # 沿用原工作台 engine/core/assigner 的逐级优先顺序，全部相同时按周稳定打破平局。
    load = Counter()
    previous = set()
    for row in past:
        for task in row.assignments:
            load[task["account"]] += 1
            if row.monday == (monday - timedelta(days=7)).isoformat():
                previous.add((task["account"], task["title"]))
    result = []
    for task in tasks:
        def rank(name):
            tie = sha256(f"{monday}|0|{name}".encode()).hexdigest()[:12]
            return ((name, task.title) in previous, load[name], task.campus not in members[name][0], tie, name)
        candidates = [name for name, (campuses, college) in members.items()
                      if (not task.campus_only or task.campus in campuses)
                      and (not task.avoid_college or (college and task.avoid_college != college))]
        if not candidates:
            raise ApiError(422, "NO_CANDIDATE", f"{task.title}没有符合校区或学院回避条件的人选")
        chosen = min(candidates, key=rank)
        result.append(dict(title=task.title, campus=task.campus, account=chosen,
                           support=task.campus not in members[chosen][0]))
        load[chosen] += 1
    return result


def differences(current, previous):
    before = {(row["title"], row["campus"]): row["account"] for row in previous}
    after = {(row["title"], row["campus"]): row["account"] for row in current}
    return [dict(title=title, campus=campus, before=before.get((title, campus)), after=after.get((title, campus)))
            for title, campus in sorted(before.keys() | after.keys())
            if before.get((title, campus)) != after.get((title, campus))]


@router.post("")
def schedule(body: Schedule, user: StudentUser):
    try:
        with session_scope() as db:
            org = require_leader(db, user)
            if body.monday.weekday() != 0:
                raise ApiError(422, "WEEK", "请选择周一")
            if len({(t.title,t.campus) for t in body.tasks}) != len(body.tasks):
                raise ApiError(422, "DUPLICATE", "请区分同一校区的任务名称或班次")
            members = active_members(db, org)
            if not members:
                raise ApiError(422, "EMPTY", "本组织尚无已激活的质检部成员")
            day = body.monday.isoformat()
            existing = db.get(W, (org, day))
            if existing and (body.confirm is not None or body.compare_monday is None):
                raise ApiError(409, "EXISTS", "本周已发布，不能重复发布")
            past = db.scalars(select(W).where(W.org == org, W.monday < day))
            items = assign(body.tasks, members, past, body.monday)
            token_payload = dict(org=org, day=day, tasks=[task.model_dump() for task in body.tasks], items=items)
            token = sha256(json.dumps(token_payload, sort_keys=True).encode()).hexdigest()
            changes = None
            if body.compare_monday:
                reference = db.get(W, (org, body.compare_monday.isoformat()))
                if not reference:
                    raise ApiError(422, "COMPARE", "该周没有本组织已发布的台账")
                changes = differences(items, reference.assignments)
            if body.confirm is not None:
                constrained = any(task.campus_only or task.avoid_college for task in body.tasks)
                if (body.confirm != [t["account"] for t in items]
                        or ((constrained or body.preview_token) and body.preview_token != token)):
                    raise ApiError(409, "CHANGED", "分配发生变化，请重新预览")
                db.add(W(org=org, monday=day, assignments=items, author=user.user_id))
                db.add(m.AuditLog(actor_id=user.user_id, action="quality.publish", target=day))
            return {"items": items, "published": body.confirm is not None,
                    "preview_token": token, "differences": changes, "can_publish": existing is None}
    except IntegrityError:
        raise ApiError(409, "EXISTS", "请刷新查看本周已发布任务") from None
