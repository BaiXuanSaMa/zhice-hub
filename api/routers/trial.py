"""管理员预分配试用身份。领取人只设置本地密码，不接受客户端指定角色。"""
import hashlib
import secrets
import time
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Request, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from api import rate_limit, security, config
from api.deps import AdminUser, TeacherUser, client_ip
from api.errors import ApiError
from db import models as m
from db.session import session_scope

router = APIRouter(prefix="/api/trial", tags=["trial"])


class Invite(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    duty: Literal["teacher", "reviewer", "student", "member", "leader"]
    username: str = Field(pattern=r"^[a-zA-Z0-9_-]{3,40}$")
    org: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{2,40}$")
    campuses: list[str] = Field(default_factory=list, max_length=10)
    college: str = Field(min_length=2, max_length=60)


class Activate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=3, max_length=40)
    code: SecretStr
    password: SecretStr


class AccountRef(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    username: str = Field(pattern=r"^[a-zA-Z0-9_-]{3,40}$")


class AccountMove(AccountRef):
    college: str = Field(min_length=2, max_length=60)
    org: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{2,40}$")
    campuses: list[str] = Field(default_factory=list, max_length=10)
    retain_leader: bool = Field(default=False, strict=True)


def digest(code: str):
    return hashlib.sha256(code.encode()).hexdigest()


@router.post("/invite")
def issue(body: Invite, user: AdminUser, response: Response):
    if body.username == config.admin_bootstrap_username():
        raise ApiError(409, "CONFLICT", "账号已保留")
    response.headers["Cache-Control"] = "no-store"
    quality = body.duty in ("member", "leader")
    if quality and (not body.org or not body.campuses or any(not c or len(c)>20 for c in body.campuses)):
        raise ApiError(422, "ORG", "质检成员和负责人须指定组织编号和可值班校区")
    if not quality and (body.org or body.campuses):
        raise ApiError(422, "ORG", "普通账号不得绑定质检组织")
    uid, code = uuid4().hex, secrets.token_urlsafe(24)
    teacher = body.duty in ("teacher", "reviewer")
    role = "teacher" if teacher else "student"
    ident = body.username if teacher else "trial-" + uid
    try:
        with session_scope() as db:
            if db.get(m.Teacher, body.username) or db.get(m.Student, body.username):
                raise ApiError(409, "CONFLICT", "编号已绑定，请核对")
            db.add(m.User(id=uid, username=body.username, display_name=body.username,
                          role=role, college=body.college, status="pending",
                          teacher_id=ident if teacher else None, student_id=None if teacher else ident))
            db.flush()
            if quality:
                db.add(m.QualityMember(user_id=uid, org=body.org, campuses=body.campuses))
            db.add(m.TrialAccess(user_id=uid, duty=body.duty, invite_digest=digest(code),
                                 expires=int(time.time()) + 86400))
            db.add(m.AuditLog(actor_id=user.user_id, action="trial.issue", target=uid,
                              detail={"duty": body.duty}))
    except IntegrityError:
        raise ApiError(409, "CONFLICT", "账号已存在，请核对") from None
    return {"code": code, "username": body.username}


@router.post("/activate")
def activate(body: Activate, request: Request):
    if not rate_limit.hit("activate:" + client_ip(request), 15, 600):
        raise ApiError(429, "RATE_LIMITED", "尝试次数过多，请稍后再试")
    password = body.password.get_secret_value()
    code = body.code.get_secret_value()
    if not 12 <= len(password) <= 128 or len(set(password)) < 6 or password in (body.username, code):
        raise ApiError(422, "VALIDATION_ERROR", "请使用12至128位独立密码，至少包含6种不同字符")
    invalid = ApiError(400, "INVITE_INVALID", "账号或邀请码无效、已使用或已过期")
    if len(code) != 32:
        raise invalid
    try:
        with session_scope() as db:
            uid = db.scalar(update(m.User).where(m.User.username == body.username,
                            m.User.status == "pending").values(status="pending").returning(m.User.id))
            if not uid:
                raise invalid
            taken = db.execute(update(m.TrialAccess).where(
                m.TrialAccess.user_id == uid, m.TrialAccess.invite_digest == digest(code),
                m.TrialAccess.expires > int(time.time())).values(invite_digest=None))
            if taken.rowcount != 1:
                raise invalid
            account = db.get(m.User, uid)
            if account.status != "pending":
                raise invalid
            if account.role == "teacher":
                db.add(m.Teacher(teacher_id=account.teacher_id, user_id=uid,
                                 name=account.username, college=account.college,
                                 scope="学院" if db.get(m.TrialAccess, uid).duty == "reviewer" else "本人"))
            else:
                db.add(m.Student(student_id=account.student_id, name=account.username,
                                 college=account.college))
            account.password_hash = security.hash_password(password)
            account.status = "active"
            db.add(m.AuditLog(actor_id=uid, action="trial.activate", target=uid))
    except IntegrityError:
        raise invalid from None
    return {"active": True}


def trial_account(db, username, statuses):
    """串行处理同一身份的激活、停用、重发和归属变更。"""
    exists = select(m.TrialAccess.user_id).where(m.TrialAccess.user_id == m.User.id).exists()
    uid = db.scalar(update(m.User).where(m.User.username == username, m.User.status.in_(statuses),
                    exists).values(status=m.User.status).returning(m.User.id))
    if not uid:
        raise ApiError(409, "ACCOUNT", "账号不存在、不是试用账号或当前状态不可操作")
    return db.get(m.User, uid), db.get(m.TrialAccess, uid)


@router.post("/invite/reissue")
def reissue(body: AccountRef, user: AdminUser, response: Response):
    response.headers["Cache-Control"] = "no-store"
    with session_scope() as db:
        account, access = trial_account(db, body.username, ("pending",))
        stamp = int(time.time())
        if access.expires > stamp:
            raise ApiError(409, "INVITE", "原邀请尚未过期")
        code = secrets.token_urlsafe(24)
        access.invite_digest = digest(code)
        access.expires = stamp + 86400
        db.add(m.AuditLog(actor_id=user.user_id, action="trial.reissue", target=account.id))
    return {"username": body.username, "code": code}


@router.post("/accounts/disable")
def disable(body: AccountRef, user: AdminUser):
    with session_scope() as db:
        account, access = trial_account(db, body.username, ("pending", "active"))
        account.status = "disabled"
        access.invite_digest = None
        access.session_version += 1
        db.add(m.AuditLog(actor_id=user.user_id, action="trial.disable", target=account.id))
    return {"status": "disabled"}


@router.post("/accounts/move")
def move(body: AccountMove, user: AdminUser):
    with session_scope() as db:
        account, access = trial_account(db, body.username, ("active",))
        member = db.get(m.QualityMember, account.id)
        original = dict(college=account.college, org=member.org if member else None, duty=access.duty)
        previous_campuses = member.campuses if member else None
        if body.retain_leader and (not member or body.org == member.org or access.duty != "leader"):
            raise ApiError(422, "ORG", "仅跨组的现任负责人可明确授予新组负责人权限")
        if member:
            if body.org is not None:
                if not body.campuses or any(not campus.strip() or len(campus.strip()) > 20 for campus in body.campuses):
                    raise ApiError(422, "ORG", "请填写有效的值班校区")
                if body.org != member.org and access.duty == "leader" and not body.retain_leader:
                    access.duty = "member"
                member.org = body.org
                member.campuses = list(dict.fromkeys(campus.strip() for campus in body.campuses))
            elif body.campuses:
                raise ApiError(422, "ORG", "修改值班校区时须指定组织")
        elif body.org or body.campuses:
            raise ApiError(422, "ORG", "当前账号没有质检组织身份")
        profile = db.get(m.Teacher, account.teacher_id) if account.teacher_id else db.get(m.Student, account.student_id)
        if not profile:
            raise ApiError(409, "ACCOUNT", "试用档案缺失，请先核对")
        current = dict(college=body.college, org=member.org if member else None, duty=access.duty)
        if current == original and previous_campuses == (member.campuses if member else None) and profile.college == body.college:
            return current
        profile.college = account.college = body.college
        access.session_version += 1
        db.add(m.AuditLog(actor_id=user.user_id, action="trial.move", target=account.id,
                          detail=dict(before=original, after=current)))
        return current


class Grant(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    username: str = Field(min_length=3, max_length=40)
    unit: Literal["双创", "团委", "学工", "教务"]
    form: str = Field(pattern=r"^[12]-[1-6]$")
    enabled: bool = Field(strict=True)


@router.post("/report-grant")
def report_grant(body: Grant, user: AdminUser):
    from teacher.reporting import FORMS
    if body.unit not in FORMS[body.form][0].split("、"):
        raise ApiError(422, "FORM", "所选责任部门与联系函表号不一致")
    with session_scope() as db:
        uid = db.scalar(select(m.User.id).join(m.TrialAccess).where(
            m.User.username == body.username, m.User.role == "teacher", m.User.status == "active",
            m.TrialAccess.duty.in_(["teacher", "reviewer"])))
        if not uid:
            raise ApiError(422, "ACCOUNT", "请核对已激活的教师账号")
        grant = db.get(m.ReportGrant, (uid, body.unit, body.form))
        if grant:
            grant.enabled = body.enabled
        else:
            db.add(m.ReportGrant(user_id=uid, unit=body.unit, form=body.form, enabled=body.enabled))
        db.add(m.AuditLog(actor_id=user.user_id, action="trial.report_grant", target=uid,
                          detail=body.model_dump(exclude={"username"})))
    return {"enabled": body.enabled}


@router.get("/reports")
def reports(user: TeacherUser):
    from api.routers.claims import identity
    with session_scope() as db:
        identity(db, user)
        rows = db.scalars(select(m.ReportGrant).where(
            m.ReportGrant.user_id == user.user_id, m.ReportGrant.enabled.is_(True)))
        return [{"unit": g.unit, "form": g.form} for g in rows]


@router.post("/reports/preview")
def preview_report(user: TeacherUser, unit: str, form: str, file: UploadFile):
    from teacher.reporting import preview
    if {"unit": unit, "form": form} not in reports(user):
        raise ApiError(403, "FORBIDDEN", "需要管理员授予该部门和表号的独立权限")
    limit = min(config.upload_max_bytes(), 5 * 1024**2)
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise ApiError(413, "SIZE", "文件超过预检大小限制")
    try:
        return preview(file.filename or "", data, unit, form)
    except Exception:
        raise ApiError(422, "TEMPLATE", "请核对责任部门、联系函表号和原始表头，仅支持单表 xlsx") from None
