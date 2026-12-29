import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from api.deps import AuthUser
from api.errors import ApiError, api_error_handler
from api.routers import claims, workload_summary
from db import models as m
from db.session import session_scope
from tools import workload_tool as rules

route = "/api/teacher/claims"
data = dict(title="合成成果", work_key="DEMO", occurred="2025-01-01",
            category="high_excellent", competition_type="high_discipline",
            level="省级", award="第一顺位奖",
            advisors=[dict(teacher_id="one", percent=60), dict(teacher_id="two", percent=40)])


@pytest.fixture
def clients(db_engine, monkeypatch):
    monkeypatch.setattr(rules, "demo_projects_enabled", lambda: False)
    def client(uid, college):
        app = FastAPI()
        app.include_router(claims.router)
        app.include_router(workload_summary.router)
        app.add_exception_handler(ApiError, api_error_handler)
        dep = claims.router.routes[0].dependant.dependencies[0].call
        app.dependency_overrides[dep] = lambda: AuthUser(uid, "teacher", uid, college, teacher_id=uid)
        return TestClient(app)
    result = []
    with session_scope() as db:
        for uid in ["one", "two", "other", "review", "outside"]:
            college = "甲院" if uid != "outside" else "乙院"
            db.add(m.User(id=uid, username=uid, college=college, teacher_id=uid, role="teacher"))
            db.flush()
            db.add(m.Teacher(teacher_id=uid, name=uid, user_id=uid, college=college))
            db.add(m.TrialAccess(user_id=uid, duty="teacher" if uid in ("two","other") else "reviewer", expires=0))
            result.append(client(uid, college))
    return result


def test_confirm_then_review(clients):
    a,b,c,d,e = clients
    assert a.post(route, json=dict(data, competition_type="top_competition",
                                   subcategory="小挑", award="国赛金奖")).status_code == 422
    assert b.post(route,json=data).status_code == 403
    assert a.post(route,json=dict(data, occurred="2024-02-29")).status_code == 422
    assert a.post(route,json=dict(data, source="approved")).status_code == 422
    created = a.post(route,json=data)
    assert created.status_code == 200, created.text
    url = route + "/" + str(created.json()["id"])
    assert not rules.query_teacher("one", 2025)["rows"]
    assert d.post(url,json=dict(action="approve",version=1)).status_code == 403
    assert b.post(url,json=dict(action="confirm",version=1)).json()["state"] == "review"
    assert not rules.query_teacher("one", 2025)["rows"]
    for client in [a,b,c,e]:
        assert client.post(url,json=dict(action="approve",version=2)).status_code == 403
    for client in [c,e]:
        assert client.get(route+"?year=2025").json() == []
    assert d.get(route+"?year=2025").json()[0]["actions"] == ["approve","return"]
    assert d.post(url,json=dict(action="approve",version=1)).status_code == 409
    assert d.post(url,json=dict(action="approve",version=2)).status_code == 200
    for uid, share in [("one",0.6),("two",0.4)]:
        row, = rules.query_teacher(uid, 2025)["rows"]
        assert row["eligible"] and row["points"] == pytest.approx(row["base_points"]*share)


def test_review_conflict(clients):
    a,_,_,d,_ = clients
    for key, expected in [("X",200),("x",409),("Y",200),("Z",200),("W",200),("V",409)]:
        item = a.post(route,json=dict(data,work_key=key,advisors=[dict(teacher_id="one",percent=100)]))
        url = route + "/" + str(item.json()["id"])
        assert d.post(url,json=dict(action="approve",version=1)).status_code == expected
        if expected == 409:
            assert d.post(url,json=dict(action="return",version=1)).status_code == 200
    assert len(rules.query_teacher("one",2025)["rows"]) == 4


def test_replace_needs_previous_members_and_independent_review(clients):
    a,b,c,d,e = clients
    def submit(payload):
        response = a.post(route,json=payload)
        assert response.status_code == 200, response.text
        return response.json()["id"]
    def step(client, pid, action, version, expected=200):
        response = client.post(f"{route}/{pid}", json=dict(action=action, version=version))
        assert response.status_code == expected, response.text
    old = submit(data)
    step(b,old,"confirm",1)
    step(d,old,"approve",2)
    higher = dict(data, level="国家（际）级", replaces=old, reason="晋级", advisors=[
        dict(teacher_id="one",percent=60),dict(teacher_id="other",percent=40)])
    new = submit(higher)
    stale = submit(higher)
    for pid in (new, stale):
        step(c,pid,"confirm",1)
        step(d,pid,"approve",2,403)
        assert any(item["id"] == pid for item in b.get(route+"?year=2025").json())
        step(b,pid,"confirm",2)
    assert rules.query_teacher("two",2025)["rows"]
    step(d,new,"approve",3)
    step(d,stale,"approve",3,409)
    assert not rules.query_teacher("two",2025)["rows"]
    assert rules.query_teacher("other",2025)["rows"][0]["project_id"] == new
    assert [row["project_id"] for row in rules.query_teacher("one",2025)["rows"]] == [new]
    assert b.get(route+"?year=2025").json()[-1]["state"] == "replaced"


def test_team_registration_and_upgrade(clients):
    first, second, _, reviewer, _ = clients
    payload = dict(data, competition_type="social_practice", level="校级重点团队", award="")
    assert first.post(route, json=payload).status_code == 422
    payload["subcategory"] = "已立项且非教学计划内实践"
    too_many = [dict(teacher_id=t, percent=p) for t,p in zip(["one","two","other"],[40,30,30])]
    assert first.post(route, json=dict(payload, advisors=too_many)).status_code == 422
    for points in [9,24]:
        pid = first.post(route, json=payload).json()["id"]
        url = route + "/" + str(pid)
        entry = second.get(route+"?year=2025").json()[0]
        assert entry["estimate"]["points"] == [round(points*.6, 2), round(points*.4, 2)]
        assert second.post(url,json=dict(action="confirm",version=1)).status_code == 200
        assert reviewer.post(url,json=dict(action="approve",version=2)).status_code == 200
        assert rules.query_teacher("two",2025)["total"] == round(points*.4, 2)
        payload.update(level="国家级重点团队", replaces=pid, reason="晋级")


def test_quota_advice_only_for_first(clients):
    first, _, _, reviewer, _ = clients
    for i in range(5):
        claim = dict(data, work_key=f"K{i}", level="省级" if i<4 else "国家级",
                     advisors=[dict(teacher_id="one",percent=100)])
        pid = first.post(route, json=claim).json()["id"]
        if i < 4:
            assert reviewer.post(f"{route}/{pid}",json=dict(action="approve",version=1)).status_code == 200
    item = first.get(route+"?year=2025").json()[0]
    assert item["limit_hint"] == dict(lowest=24, higher=True, keys=["K3","K2","K1","K0"])
    assert "limit_hint" not in reviewer.get(route+"?year=2025").json()[0]
    assert rules.query_teacher("one",2025)["total"] == 96


def test_independent_grant_and_preview(clients):
    from io import BytesIO
    from openpyxl import Workbook
    from api.routers import trial
    from types import SimpleNamespace
    from sqlalchemy import select
    client = clients[3]
    client.app.include_router(trial.router)
    teacher_dep = next(r for r in trial.router.routes if r.path.endswith("/reports")).dependant.dependencies[0].call
    client.app.dependency_overrides[teacher_dep] = lambda: AuthUser("review","teacher","review","甲院",teacher_id="review")
    admin = SimpleNamespace(user_id="admin")
    def allow(enabled):
        trial.report_grant(trial.Grant(username="review",unit="学工",form="2-4",enabled=enabled),admin)
    path = "/api/trial/reports"
    assert client.get(path).json() == []
    allow(True)
    assert client.get(path).json() == [{"unit":"学工","form":"2-4"}]
    book = Workbook()
    sheet = book.active
    sheet["A1"],sheet["C1"],sheet["I1"]="序号","指导学生组织名称","工作量合计"
    sheet["C2"],sheet["D3"],sheet["K2"]="虚构社团","=1+2","不得回传"
    raw=BytesIO()
    book.save(raw)
    def check(unit, label="学工", num=5):
        return client.post(path+"/preview", params=dict(unit=unit,form="2-4"), files={
            "file":(f"附件2-表格{num}【{label}负责部分】.xlsx",raw.getvalue())})
    assert check("团委").status_code == 403
    assert check("学工","团委",4).status_code == 422
    result=check("学工")
    assert result.status_code == 200, result.text
    assert result.json()["candidates"] == [2] and result.json()["check"] == [3]
    assert "不得回传" not in result.text and "虚构社团" not in result.text
    with session_scope() as db:
        assert db.scalar(select(m.GuidanceProject.id)) is None
    allow(False)
    assert check("学工").status_code == 403


def test_import_transaction_and_first_confirmation(clients):
    from io import BytesIO
    from types import SimpleNamespace
    from openpyxl import load_workbook
    from fastapi import UploadFile
    from api.routers.claim_import import batch,template
    book = load_workbook(BytesIO(template()))
    values = ["合成项目","WK1","2025-01-01","高级别学科竞赛","","省级","第一顺位奖","one=60,two=40"]
    book.active.append(values)
    def submit(confirm):
        out=BytesIO()
        book.save(out)
        return batch(UploadFile(BytesIO(out.getvalue())),SimpleNamespace(user_id="admin"),confirm)
    a,b,_,review,_ = clients
    assert not submit(False)["saved"]
    assert a.get(route+"?year=2025").json() == []
    book.active.append([values[0],"WK2",*values[2:-1],"one=10,two=90"])
    with pytest.raises(ApiError):
        submit(True)
    assert a.get(route+"?year=2025").json() == []
    book.active["H3"]="one=100"
    assert submit(True)["count"] == 2
    with pytest.raises(ApiError):
        submit(True)
    solo = a.get(route+"?year=2025").json()[0]
    assert solo["state"]=="confirm" and not solo["confirmed"]
    assert review.get(route+"?year=2025").json()==[]
    assert a.post(route+"/"+str(solo["id"]),json=dict(action="confirm",version=1)).json()["state"]=="review"
    assert not rules.query_teacher("one",2025)["rows"]


def test_report_workflow(clients,monkeypatch):
    from api.routers import reports as r
    from datetime import datetime,timedelta
    from base64 import b64decode
    from io import BytesIO
    from openpyxl import load_workbook
    stamp = r.DEADLINE-timedelta(days=1)
    monkeypatch.setattr(r,"now",lambda:stamp)
    owner = AuthUser("one","teacher","one","甲院",teacher_id="one")
    admin = AuthUser("admin","admin","admin")
    with session_scope() as db:
        db.add(m.ReportGrant(user_id="one",unit="学工",form="2-4",enabled=True))
    batch = r.Batch(unit="学工",form="2-4",publicized=True,items=[
        dict(code="Q1",title="合成活动",occurred="2026-12-03")])
    def action(bid,event,actor=owner,end=None):
        return r.act(bid,r.Action(action=event,confirmed_end=end),actor)
    bid = r.submit(batch,owner)["id"]
    assert len(r.listing(owner))==len(r.listing(admin))==1
    with pytest.raises(ApiError):
        action(bid,"approve")
    action(bid,"return",admin)
    bid = r.submit(batch,owner)["id"]
    action(bid,"approve",admin)
    with pytest.raises(ApiError):
        action(bid,"submitted")
    with pytest.raises(ApiError):
        action(bid,"export",end="2026-12-01")
    def export(bid):
        result = action(bid,"export",end="2026-12-31")
        return load_workbook(BytesIO(b64decode(result["xlsx"])))
    assert export(bid)["正常"]["C2"].value == 1
    assert not any(row["submitted"] for row in r.listing(owner))
    action(bid,"submitted")
    with pytest.raises(ApiError):
        r.submit(batch,owner)
    stamp += timedelta(hours=1)
    batch.items[0].code = "Q2"
    second = r.submit(batch,owner)["id"]
    action(second,"approve",admin)
    book = export(second)
    assert book["正常"].max_row==1 and book["待补报"]["C2"].value==1


def test_cross_college_summary_and_personal_attachment(clients, monkeypatch):
    first, second, _, reviewer, outside = clients
    # outside 是乙院审核人，也参与此成果。机构汇总按档案学院分配。
    payload = dict(data, advisors=[dict(teacher_id="one", percent=60),
                                   dict(teacher_id="outside", percent=40)])
    root = "/api/teacher/workload"
    summary = root + "/summary?year=2025"
    exported = root + "/summary.csv?year=2025"
    old = first.post(route, json=payload).json()["id"]
    form = f"{root}/approval/{old}.pdf"
    assert first.get(form).status_code == 404
    assert reviewer.get(summary).json()["projects"] == 0
    assert outside.post(f"{route}/{old}", json=dict(action="confirm", version=1)).is_success
    assert reviewer.post(f"{route}/{old}", json=dict(action="approve", version=2)).is_success
    assert reviewer.get(summary).json()["teachers"] == [
        dict(college="甲院", teacher_id="one", projects=1, points=14.4)]
    assert outside.get(summary).json()["points"] == 9.6
    assert second.get(summary).status_code == second.get(exported).status_code == 403
    assert reviewer.get(summary + "&college=乙院").status_code == 403
    assert reviewer.get(exported + "&college=乙院").status_code == 403
    assert "outside" not in reviewer.get(exported).text
    with session_scope() as db:
        db.add(m.User(id="admin", username="admin", role="admin", status="active"))
        db.flush()
        school = workload_summary.summary(db, AuthUser("admin", "admin", "管理员"), 2025, None)
    assert school["projects"] == 1 and school["points"] == 24
    assert {r["college"]: r["points"] for r in school["colleges"]} == {"甲院": 14.4, "乙院": 9.6}
    captured = {}
    def render(**fields):
        captured.update(fields)
        return b"%PDF-test"
    monkeypatch.setattr(workload_summary, "approval_pdf", render)
    assert outside.get(form).is_success
    assert (captured["college"], captured["percent"], captured["points"]) == ("乙院", 40, 9.6)
    assert second.get(form).status_code == reviewer.get(form).status_code == 404
    higher = dict(payload, level="国家级", award="第六顺位及其他奖", replaces=old, reason="晋级")
    new = first.post(route, json=higher).json()["id"]
    assert outside.post(f"{route}/{new}", json=dict(action="confirm", version=1)).is_success
    assert reviewer.get(summary).json()["points"] == 14.4
    assert reviewer.post(f"{route}/{new}", json=dict(action="approve", version=2)).is_success
    assert first.get(form).status_code == 404
    assert reviewer.get(summary).json()["points"] == 18
    assert outside.get(summary).json()["points"] == 12
