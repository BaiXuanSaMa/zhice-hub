"""只统计成果，不读取个人分值。批次与实际报送分离，不自动发给外部。"""
from base64 import b64encode
from datetime import datetime, date
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, update, delete, or_, func
from sqlalchemy.exc import IntegrityError

from api.deps import AdminUser, TeacherUser
from api.errors import ApiError
from api.routers.claims import identity
from db import models as m
from db.session import session_scope
from teacher.reporting import Achievement, DEADLINE, FORMS, YEAR, departmental_xlsx

router = APIRouter(prefix="/api/reports", tags=["teacher"])
B = m.ReportBatch
L = m.ReportItemLock
G = m.ReportGrant
OPEN = ("correction_draft", "review", "approved", "exported")


class Item(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    code: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    title: str = Field(min_length=1,max_length=160)
    occurred: date


class Batch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    unit: str
    form: str
    publicized: bool = Field(strict=True)
    items: list[Item] = Field(min_length=1, max_length=500)


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["publicize","approve","return","export","submitted"]
    confirmed_end: date | None = None


class Handoff(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    unit: str
    form: str
    outgoing: str = Field(min_length=3, max_length=40)
    incoming: str = Field(min_length=3, max_length=40)


class Correction(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    username: str = Field(min_length=3, max_length=40)
    reason: str = Field(min_length=1, max_length=300)
    items: list[Item] = Field(max_length=500)


def now():
    return datetime.now(DEADLINE.tzinfo)


def check_grant(db, user, unit, form):
    identity(db,user)
    grant = db.execute(update(G).where(G.user_id == user.user_id, G.unit == unit,
                                      G.form == form, G.enabled.is_(True)).values(enabled=True))
    if grant.rowcount != 1 or form not in FORMS or unit not in FORMS[form][0].split("、"):
        raise ApiError(403,"FORBIDDEN","需要独立的部门与表号授权")


def audit(db, user, bid, event, detail=None):
    db.add(m.AuditLog(actor_id=user.user_id, action="report." + event, target=bid, detail=detail))


def active_operator(db, username):
    uid = db.scalar(select(m.User.id).join(m.TrialAccess).where(
        m.User.username == username, m.User.role == "teacher", m.User.status == "active",
        m.TrialAccess.duty.in_(("teacher", "reviewer"))))
    if not uid:
        raise ApiError(422, "ACCOUNT", "请核对已激活的试用教师账号")
    return uid


def snapshot_items(items, stamp):
    if any(i.occurred.year != YEAR or i.occurred > stamp.date() or i.title[0] in "=+-@" for i in items):
        raise ApiError(422, "INVALID", "请核对实际成果日期和名称")
    if len({i.code.upper() for i in items}) != len(items):
        raise ApiError(409, "CONFLICT", "同一批次含重复年度成果编号")
    return [i.model_dump(mode="json") for i in items]


def item_keys(items):
    return {f"{YEAR}:{item['code'].upper()}" for item in items}


def hold_items(db, batch, keys):
    db.add_all(L(item_key=key, batch=batch) for key in sorted(keys))


def original_batch(db, batch):
    while batch.replaces:
        batch = db.get(B, batch.replaces)
    return batch


def workbook(db, batch, end):
    origin = original_batch(db, batch)
    rows = [Achievement(i["code"], batch.form, i["title"], date.fromisoformat(i["occurred"]),
                        datetime.fromisoformat(origin.created)) for i in batch.items]
    previous = datetime.fromisoformat(origin.previous) if origin.previous else None
    correction = None
    if batch.replaces:
        correction = {"说明": "整批更正版，替换所列上一版本", "责任部门": batch.unit,
                      "联系函表号": batch.form, "原批次": batch.replaces,
                      "更正批次": batch.id, "更正原因": batch.correction_reason}
    return departmental_xlsx(rows, previous, confirmed_end=end, correction=correction)


@router.get("")
def listing(user: TeacherUser):
    with session_scope() as db:
        query = select(B).order_by(B.created.desc())
        if user.role != "admin":
            identity(db,user)
            allowed = select(G.user_id).where(G.user_id==user.user_id, G.enabled.is_(True),
                                               G.unit==B.unit, G.form==B.form).exists()
            query = query.where(B.owner == user.user_id, allowed, or_(
                B.state.in_(OPEN), B.original_owner.is_(None), B.original_owner == user.user_id))
        rows = []
        for batch in db.scalars(query):
            origin = original_batch(db, batch)
            row = dict(id=batch.id, unit=batch.unit, form=batch.form, state=batch.state,
                       created=batch.created, submitted=batch.submitted, items=batch.items,
                       supplement=bool(origin.previous) or datetime.fromisoformat(origin.created) > DEADLINE,
                       correction=bool(batch.replaces), correction_reason=batch.correction_reason)
            if user.role == "admin":
                row.update(replaces=batch.replaces, superseded_by=batch.superseded_by)
            rows.append(row)
        return rows


@router.get("/statistics")
def statistics(user: AdminUser, year: int):
    if year != YEAR:
        return []
    with session_scope() as db:
        batches = db.scalars(select(B).where(B.state != "returned", B.superseded_by.is_(None)))
        groups = {}
        for batch in batches:
            row = groups.setdefault((batch.unit, batch.form), dict(unit=batch.unit, form=batch.form,
                                    reported_batches=0, reported_items=0, pending_batches=0))
            if batch.state == "submitted":
                row["reported_batches"] += 1
                row["reported_items"] += len(batch.items)
            else:
                row["pending_batches"] += 1
    return [groups[key] for key in sorted(groups)]


@router.post("/handoff")
def handoff(body: Handoff, user: AdminUser):
    if body.outgoing == body.incoming or body.form not in FORMS or body.unit not in FORMS[body.form][0].split("、"):
        raise ApiError(422, "SCOPE", "请核对接交人员、责任部门和表号")
    try:
        with session_scope() as db:
            outgoing = db.scalar(select(m.User.id).where(m.User.username == body.outgoing))
            incoming = active_operator(db, body.incoming)
            scope = (G.unit == body.unit, G.form == body.form)
            revoked = db.execute(update(G).where(*scope, G.user_id == outgoing, G.enabled.is_(True))
                                 .values(enabled=False))
            if revoked.rowcount != 1:
                raise ApiError(409, "CONFLICT", "原经办人已无此表权限，请刷新核对")
            grant = db.get(G, (incoming, body.unit, body.form))
            if grant:
                grant.enabled = True
            else:
                db.add(G(user_id=incoming, unit=body.unit, form=body.form, enabled=True))
            moved = db.scalars(update(B).where(B.unit == body.unit, B.form == body.form,
                               B.owner == outgoing, B.state.in_(OPEN)).values(
                                   original_owner=func.coalesce(B.original_owner, B.owner), owner=incoming)
                               .returning(B.id)).all()
            detail = dict(outgoing=outgoing, incoming=incoming, unit=body.unit, form=body.form)
            audit(db, user, f"{body.unit}:{body.form}", "handoff_grant", detail)
            for bid in moved:
                audit(db, user, bid, "handoff", detail)
            return {"transferred": len(moved)}
    except IntegrityError:
        raise ApiError(409, "CONFLICT", "权限已变化，请刷新核对") from None


@router.post("/{bid}/correction")
def start_correction(bid: str, body: Correction, user: AdminUser):
    try:
        with session_scope() as db:
            base = db.get(B, bid)
            if not base or base.state != "submitted" or base.superseded_by:
                raise ApiError(409, "CONFLICT", "只能更正当前有效的已报批次")
            uid = active_operator(db, body.username)
            grant = db.execute(update(G).where(G.user_id == uid, G.unit == base.unit,
                               G.form == base.form, G.enabled.is_(True)).values(enabled=True))
            if grant.rowcount != 1:
                raise ApiError(422, "ACCOUNT", "请指定该部门及表号当前已授权的经办人")
            current = db.execute(update(B).where(B.id == bid, B.superseded_by.is_(None))
                                 .values(state="submitted"))
            if current.rowcount != 1:
                raise ApiError(409, "CONFLICT", "只能更正当前有效的已报批次")
            stamp = now()
            items = snapshot_items(body.items, stamp)
            new_id = uuid4().hex
            db.add(B(id=new_id, unit=base.unit, form=base.form, owner=uid, replaces=bid,
                     correction_reason=body.reason, state="correction_draft", created=stamp.isoformat(),
                     open_scope=f"{YEAR}:{base.unit}:{base.form}", items=items))
            db.flush()
            hold_items(db, new_id, item_keys(items) - item_keys(base.items))
            audit(db, user, new_id, "correction_started", dict(replaces=bid, owner=uid))
            return {"id": new_id}
    except IntegrityError:
        raise ApiError(409, "CONFLICT", "存在未完成批次或成果编号重复，请人工核对") from None


@router.get("/{bid}/history")
def batch_history(bid: str, user: AdminUser):
    with session_scope() as db:
        batch = db.get(B, bid)
        if not batch:
            raise ApiError(404, "NOT_FOUND", "未找到批次")
        events = db.scalars(select(m.AuditLog).where(m.AuditLog.target == bid,
                            m.AuditLog.action.startswith("report.")).order_by(m.AuditLog.id)).all()
        user_ids = {batch.owner, batch.original_owner} | {e.actor_id for e in events}
        for event in events:
            if event.action == "report.handoff":
                user_ids.update((event.detail["outgoing"], event.detail["incoming"]))
        names = dict(db.execute(select(m.User.id, m.User.username).where(m.User.id.in_(user_ids))).all())
        return dict(original_owner=names.get(batch.original_owner or batch.owner), owner=names.get(batch.owner),
                    events=[dict(action=e.action, actor=names.get(e.actor_id), date=e.created_at,
                                 detail={key: names.get(uid, uid) for key, uid in e.detail.items()}
                                 if e.action == "report.handoff" else e.detail) for e in events])


@router.get("/{bid}/archive.xlsx")
def archived_workbook(bid: str, user: AdminUser):
    with session_scope() as db:
        batch = db.get(B, bid)
        if not batch or batch.state != "submitted":
            raise ApiError(404, "NOT_FOUND", "未找到已报存档")
        data = workbook(db, batch, date(YEAR, 12, 31))
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Cache-Control": "no-store", "Content-Disposition":
                             f'attachment; filename="{YEAR}-{bid}.xlsx"'})


@router.post("")
def submit(body:Batch,user:TeacherUser):
    try:
        with session_scope() as db:
            check_grant(db,user,body.unit,body.form)
            stamp = now()
            if not body.publicized:
                raise ApiError(422,"INVALID","请确认公示无异议")
            items = snapshot_items(body.items, stamp)
            prior = db.scalar(select(B.submitted).where(B.unit==body.unit,B.form==body.form,
                              B.state=="submitted", B.replaces.is_(None)).order_by(B.submitted.desc()).limit(1))
            bid = uuid4().hex
            db.add(B(id=bid, unit=body.unit, form=body.form, owner=user.user_id,
                     state="review", created=stamp.isoformat(),previous=prior,
                     open_scope=f"{YEAR}:{body.unit}:{body.form}", items=items))
            db.flush()
            hold_items(db, bid, item_keys(items))
            audit(db,user,bid,"publicized")
            return {"id":bid}
    except IntegrityError:
        raise ApiError(409,"CONFLICT","存在未完成批次或年度成果编号重复，请人工核对，勿重复报送") from None


@router.post("/{bid}")
def act(bid:str, body:Action, user:TeacherUser):
    with session_scope() as db:
        b = db.get(B,bid)
        review = body.action in ("approve","return")
        forbidden = ApiError(403,"FORBIDDEN","当前无权办理该批次")
        if not b:
            raise forbidden
        if review:
            if user.role != "admin" or user.user_id == b.owner:
                raise forbidden
        else:
            if b.owner != user.user_id:
                raise forbidden
            check_grant(db,user,b.unit,b.form)
        allowed = {"publicize":["correction_draft"], "approve":["review"],
                   "return":["review", "correction_draft"], "export":["approved","exported"],
                   "submitted":["exported"]}
        if b.replaces:
            allowed["return"].extend(("approved", "exported"))
        conflict = ApiError(409,"CONFLICT","批次状态不符，请刷新")
        if b.state not in allowed[body.action]:
            raise conflict
        target = {"publicize":"review", "approve":"approved", "return":"returned",
                  "export":"exported", "submitted":"submitted"}[body.action]
        values = {"state":target}
        response = {"state":target}
        if target == "exported":
            if body.confirmed_end != date(YEAR,12,31):
                raise ApiError(422,"DATE","导出前请确认全年统计至2026-12-31")
            data = workbook(db, b, body.confirmed_end)
            response["xlsx"] = b64encode(data).decode("ascii")
        if target in ("returned","submitted"):
            values["open_scope"] = None
        if target == "submitted":
            values["submitted"] = now().isoformat()
        changed = db.execute(update(B).where(B.id==bid, B.state==b.state, B.owner==b.owner).values(**values))
        if changed.rowcount != 1:
            raise conflict
        if target == "returned":
            db.execute(delete(L).where(L.batch==bid))
        if target == "submitted" and b.replaces:
            replaced = db.execute(update(B).where(B.id == b.replaces, B.state == "submitted",
                                  B.superseded_by.is_(None)).values(superseded_by=bid))
            if replaced.rowcount != 1:
                raise conflict
            keys = item_keys(b.items)
            db.execute(update(L).where(L.batch == b.replaces, L.item_key.in_(keys)).values(batch=bid))
            db.execute(delete(L).where(L.batch == b.replaces))
            audit(db, user, b.replaces, "superseded", dict(replacement=bid))
        audit(db,user,bid,body.action)
        return response
