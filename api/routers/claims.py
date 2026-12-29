"""个人登记与学院审核。登记后内容不可变，退回后重新登记。"""
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from api.deps import TeacherUser
from api.errors import ApiError
from db import models as m
from db.session import session_scope
from tools import workload_tool as rules

router = APIRouter(prefix="/api/teacher/claims", tags=["teacher"])
R = m.WorkloadReview
P = m.GuidanceProject


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, str_max_length=160)


class Advisor(Strict):
    teacher_id: str = Field(min_length=1, max_length=40)
    percent: int = Field(strict=True, gt=0, le=100)


class Claim(Strict):
    title: str = Field(min_length=1)
    work_key: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    occurred: date
    replaces: int | None = Field(default=None, gt=0)
    reason: str = ""
    category: Literal["high_excellent", "high_breakthrough", "general"]
    competition_type: Literal["high_discipline", "general_discipline", "top_competition",
                              "challenge_cup_special", "arts_sports", "dachuang", "school_dachuang",
                              "social_practice"]
    subcategory: str = ""
    level: str
    award: str = ""
    advisors: list[Advisor] = Field(min_length=1, max_length=30)


class Decision(Strict):
    action: Literal["confirm", "approve", "return"]
    version: int = Field(ge=1)


def identity(db, user):
    account = db.get(m.User, user.user_id)
    grant = db.get(m.TrialAccess, user.user_id)
    if not (account and grant and account.status == "active" and account.role == "teacher"
            and account.teacher_id and account.teacher_id == user.teacher_id
            and account.college and account.college == user.college
            and grant.duty in ("teacher", "reviewer")):
        raise ApiError(403, "FORBIDDEN", "需要已激活的试用教师身份")
    return grant.duty == "reviewer"


def audit(db, user, pid, action):
    db.add(m.AuditLog(actor_id=user.user_id, action="claim." + action, target=str(pid)))


@router.post("")
def create(body: Claim, user: TeacherUser):
    with session_scope() as db:
        identity(db, user)
        return register(db, body, user)


def register(db, body, user, *, imported=False):
    today = datetime.now(timezone(timedelta(hours=8))).date()
    if not date(2024, 3, 1) <= body.occurred <= today:
        raise ApiError(422, "DATE", "成果日期须在2024年3月1日至今天之间")
    ids = [a.teacher_id for a in body.advisors]
    if imported:
        if body.replaces:
            raise ApiError(422, "REPLACE", "替换只能由第一指导教师发起")
        college = db.scalar(select(m.User.college).where(m.User.teacher_id == ids[0],
                            m.User.role == "teacher", m.User.status == "active"))
        if not college:
            raise ApiError(422, "TEAM", "请核对第一指导教师的试用编号")
    else:
        college = user.college
    if not imported and ids[0] != user.teacher_id:
        raise ApiError(403, "FORBIDDEN", "由第一指导教师发起登记")
    shares = [a.percent for a in body.advisors]
    if body.competition_type == "social_practice":
        if len(ids) > 2 or body.subcategory != "已立项且非教学计划内实践" or body.award:
            raise ApiError(422, "TEAM", "重点团队须已立项、非教学计划内实践，限1至2名指导教师，奖项留空")
    if body.competition_type == "top_competition" and not rules.subcategory_tag(
            body.competition_type, body.subcategory):
        raise ApiError(422, "RULE", "请明确填写中国国际大学生创新大赛、小挑或大挑")
    if body.competition_type == "top_competition":
        if ((body.award.startswith(("国赛", "全国")) and body.level != "国家级")
                or (body.award.startswith(("省赛", "省级")) and body.level not in ("省级", "省赛", "省部级"))):
            raise ApiError(422, "RULE", "奖项名称与所填级别冲突，请核对获奖文件")
    if body.competition_type in ("dachuang", "school_dachuang") and body.award not in ("", "结题"):
        raise ApiError(422, "RULE", "大创与攀登仅计结题，奖项请留空或填写结题")
    if sum(shares) != 100 or shares[0] < 40 or sorted(shares, reverse=True) != shares:
        raise ApiError(422, "SHARES", "比例合计须为100%，首位至少40%，按比例从高到低填写")
    fields = body.model_dump(exclude={"occurred", "advisors", "work_key", "replaces", "reason"})
    fields.update(year=body.occurred.year, work_key=body.work_key.upper(),
                  result_status=rules._status_requirement(body.competition_type))
    advisors = [dict(teacher_id=a.teacher_id, order=i, share=a.percent / 100)
                for i, a in enumerate(body.advisors, 1)]
    errors = rules.validate_project(dict(**fields, advisors=advisors))
    if errors:
        raise ApiError(422, "RULE", errors[0])
    valid = db.scalars(select(m.User.teacher_id).join(m.TrialAccess).where(
        m.User.teacher_id.in_(ids), m.User.status == "active", m.User.role == "teacher",
        m.TrialAccess.duty.in_(["teacher", "reviewer"]))).all()
    if set(valid) != set(ids):
        raise ApiError(422, "TEAM", "请核对团队成员的试用编号与激活状态")
    project = P(**fields, source="pending", advisors=[
        m.GuidanceAdvisor(teacher_id=a["teacher_id"], advisor_order=a["order"],
                          share=a["share"], is_first=a["order"] == 1) for a in advisors])
    db.add(project)
    db.flush()
    if body.replaces:
        previous = db.get(P, body.replaces)
        record = db.get(R, body.replaces)
        if not (body.reason and previous and record and record.state == "approved"
                and previous.source == "approved" and record.college == user.college
                and previous.year == project.year and previous.competition_type == project.competition_type
                and previous.advisors[0].teacher_id == user.teacher_id):
            raise ApiError(422, "REPLACE", "请填写理由，选择本人首位、同年同类且已审核的记录")
        if previous.work_key == project.work_key:
            new_rank = rules.level_priority(project.level)
            old_rank = rules.level_priority(previous.level)
            if new_rank is None or old_rank is None or new_rank >= old_rank:
                raise ApiError(422, "LEVEL", "须能确认同一作品晋级，级别不明确请先核实")
        else:
            prefix = f"{project.year}:{project.competition_type}:{user.teacher_id}:"
            slots = [prefix + str(i) for i in range(4)]
            if len(db.scalars(select(R.project_id).where(R.quota_slot.in_(slots))).all()) != 4:
                raise ApiError(409, "LIMIT", "首位未满4项，不能替换另一作品")
        ids.extend(a.teacher_id for a in previous.advisors)
    state = "review" if not imported and len(set(ids)) == 1 else "confirm"
    db.add(R(project_id=project.id, occurred=body.occurred.isoformat(), college=college,
             state=state, confirmed=[] if imported else [ids[0]], version=1))
    if body.replaces:
        db.flush()
        db.add(m.Replacement(new_id=project.id, old_id=body.replaces, reason=body.reason))
    audit(db, user, project.id, "import" if imported else "create")
    return {"id": project.id, "state": state}


def actions(review, ids, user, reviewer):
    if review.state == "confirm" and user.teacher_id in ids and user.teacher_id not in review.confirmed:
        return ["confirm", "return"]
    if (review.state == "review" and reviewer and review.college == user.college
            and user.teacher_id not in ids and set(review.confirmed) == set(ids)):
        return ["approve", "return"]
    return []


def team(project):
    return [dict(teacher_id=a.teacher_id, percent=int(a.share * 100)) for a in project.advisors]


def estimate(p):
    result = rules.calc_project({key: getattr(p, key) for key in (
        "category", "competition_type", "subcategory", "level", "award", "result_status")})
    if not result["ok"]:
        return None
    advisors = [dict(teacher_id=a.teacher_id, order=a.advisor_order, share=float(a.share))
                for a in p.advisors]
    allocation = rules.distribute(result["base_points"], advisors)
    if not allocation["ok"]:
        return None
    return dict(detail=result["detail"], base=result["base_points"],
                points=[row["points"] for row in allocation["rows"]])


def describe(db, p, r, user, reviewer):
    proposal = db.get(m.Replacement, p.id)
    ids = [a.teacher_id for a in p.advisors]
    previous = None
    if proposal:
        old = db.get(P, proposal.old_id)
        ids.extend(a.teacher_id for a in old.advisors)
        previous = dict(id=old.id, title=old.title, level=old.level, award=old.award,
                        advisors=team(old), reason=proposal.reason)
    return dict(id=p.id, title=p.title, work_key=p.work_key, occurred=r.occurred,
                category=p.category, competition_type=p.competition_type,
                subcategory=p.subcategory, level=p.level, award=p.award,
                state=r.state, version=r.version, confirmed=r.confirmed, previous=previous,
                advisors=team(p), estimate=estimate(p), actions=actions(r, ids, user, reviewer))


def advise_limit(entries, first):
    """仅在首位本人的可见记录中作比较，不改状态、不向其他人披露其余项目。"""
    groups = {}
    for item in entries:
        kind = item["competition_type"]
        if item["advisors"][0]["teacher_id"] == first and kind in rules._cap_applies_to():
            groups.setdefault(kind, []).append(item)
    for group in groups.values():
        counted = [e for e in group if e["state"] == "approved"]
        if len(counted) != 4 or not all(e["estimate"] for e in counted):
            continue
        minimum = min(e["estimate"]["base"] for e in counted)
        keys = [e["work_key"] for e in counted if e["estimate"]["base"] == minimum]
        for e in group:
            if (e["state"] not in ("confirm", "review") or e["previous"] or not e["estimate"]
                    or any(old["work_key"] == e["work_key"] for old in counted)):
                continue
            e["limit_hint"] = dict(lowest=minimum, keys=keys,
                                   higher=e["estimate"]["base"] > minimum)


@router.get("")
def listing(user: TeacherUser, year: int):
    with session_scope() as db:
        reviewer = identity(db, user)
        visible = P.advisors.any(m.GuidanceAdvisor.teacher_id == user.teacher_id)
        old_ids = select(m.GuidanceAdvisor.project_id).where(m.GuidanceAdvisor.teacher_id == user.teacher_id)
        visible = visible | P.id.in_(select(m.Replacement.new_id).where(m.Replacement.old_id.in_(old_ids)))
        if reviewer:
            visible = visible | ((R.college == user.college) & (R.state == "review"))
        rows = db.execute(select(P, R).join(R).where(P.year == year, visible).order_by(P.id.desc()))
        entries = [describe(db, p, r, user, reviewer) for p, r in rows]
        advise_limit(entries, user.teacher_id)
        return entries


def reserve(db, project, first):
    key = f"{project.year}:{project.competition_type}:"
    values = dict(approved_key=key + project.work_key)
    if db.scalar(select(R.project_id).where(R.approved_key == values["approved_key"])):
        raise ApiError(409, "DUPLICATE", "同年同类作品已有记录，请人工核对最高级别")
    if project.competition_type in rules._cap_applies_to():
        slots = [key + first + ":" + str(i) for i in range(4)]
        taken = set(db.scalars(select(R.quota_slot).where(R.quota_slot.in_(slots))))
        if len(taken) == len(slots):
            raise ApiError(409, "LIMIT", "首位同类已有4项，请人工复核，本项仍待审")
        values["quota_slot"] = next(s for s in slots if s not in taken)
    return values


@router.post("/{pid}")
def decide(pid: int, body: Decision, user: TeacherUser):
    conflict = ApiError(409, "CONFLICT", "审核记录有变化，请刷新后核对")
    try:
        with session_scope() as db:
            reviewer = identity(db, user)
            review = db.get(R, pid)
            project = db.get(P, pid) if review else None
            ids = [a.teacher_id for a in project.advisors] if project else []
            proposal = db.get(m.Replacement, pid)
            if proposal:
                old = db.get(P, proposal.old_id)
                ids.extend(a.teacher_id for a in old.advisors)
            if not review or body.action not in actions(review, ids, user, reviewer):
                raise ApiError(403, "FORBIDDEN", "当前无权执行该操作")
            if review.version != body.version or project.source != "pending":
                raise conflict
            changes = dict(version=body.version + 1, state="returned")
            if body.action == "confirm":
                confirmed = review.confirmed + [user.teacher_id]
                changes.update(confirmed=confirmed, state="review" if set(ids) == set(confirmed) else "confirm")
            elif body.action == "approve":
                if not estimate(project):
                    raise ApiError(422, "RULE", "当前规则无法核算，请退回核实")
                if proposal:
                    changed = db.execute(update(R).where(
                        R.project_id == old.id, R.state == "approved").values(
                        state="replaced", approved_key=None, quota_slot=None, version=R.version + 1))
                    if changed.rowcount != 1 or old.source != "approved":
                        raise conflict
                    old.source = "replaced"
                    audit(db, user, old.id, "replace")
                changes.update(state="approved", **reserve(db, project, ids[0]))
            result = db.execute(update(R).where(R.project_id == pid, R.version == body.version).values(**changes))
            if result.rowcount != 1:
                raise conflict
            if body.action != "confirm":
                project.source = changes["state"]
            audit(db, user, pid, body.action)
            return {"state": changes["state"]}
    except IntegrityError:
        raise conflict from None
