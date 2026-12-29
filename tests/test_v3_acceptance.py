"""本机隔离试用。使用临时密钥、虚构人员、进程内 HTTPS 客户端，禁止真实外发。"""
from secrets import token_urlsafe
import sqlite3
from argparse import Namespace

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient


def test_upgrade_and_restore_copy(tmp_path):
    live = tmp_path / "old.db"
    saved = tmp_path / "before.db"
    restored = tmp_path / "restored.db"
    config = Config("alembic.ini")
    config.cmd_opts = Namespace(x=["db_url=sqlite:///" + live.as_posix()])
    command.upgrade(config, "0004")
    with sqlite3.connect(live) as db, sqlite3.connect(saved) as snapshot:
        db.execute("INSERT INTO students(student_id,name) VALUES ('trial','合成样本')")
        db.commit()
        db.backup(snapshot)
    command.upgrade(config, "0010")
    with sqlite3.connect(live) as db:
        db.execute("INSERT INTO users (id, role, username) VALUES ('old-trial', 'teacher', 'old-trial')")
        db.execute("INSERT INTO trial_access (user_id, duty, expires) VALUES ('old-trial', 'teacher', 0)")
        db.execute("INSERT INTO report_batches (id,unit,form,owner,state,created,items) "
                   "VALUES ('old-batch','学工','2-4','old-trial','submitted','2026-12-20T08:00:00+08:00','[]')")
        db.execute("INSERT INTO quality_weeks VALUES ('OLD-ORG','2026-12-21','[]','old-trial')")
    command.upgrade(config, "head")
    with sqlite3.connect(live) as db:
        assert db.execute("SELECT version_num FROM alembic_version").fetchone() == ("0013",)
        assert db.execute("SELECT name FROM students WHERE student_id='trial'").fetchone() == ("合成样本",)
        assert db.execute("SELECT owner, original_owner, replaces FROM report_batches").fetchone() == ("old-trial", None, None)
        assert db.execute("SELECT user_id, session_version FROM trial_access").fetchone() == ("old-trial", 0)
        assert db.execute("SELECT org, assignments FROM quality_weeks").fetchone() == ("OLD-ORG", "[]")
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        db.execute("INSERT INTO model_budget VALUES ('2026-12',100,1,1)")
    with sqlite3.connect(saved) as snapshot, sqlite3.connect(restored) as copy:
        snapshot.backup(copy)
        assert copy.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert copy.execute("SELECT version_num FROM alembic_version").fetchone()==("0004",)
        assert copy.execute("SELECT name FROM students WHERE student_id='trial'").fetchone()==("合成样本",)
    with sqlite3.connect(live) as db:
        assert db.execute("SELECT reserved FROM model_budget").fetchone()==(100,)


def test_main_production_mode(db_engine, monkeypatch):
    from api import rate_limit
    from api.main import create_app
    from api.seed import ensure_startup_seed
    admin_pwd = token_urlsafe(36)
    for key,value in dict(APP_ENV="production", ADMIN_BOOTSTRAP_USERNAME="trialadmin",
                          ADMIN_BOOTSTRAP_PASSWORD=admin_pwd, JWT_SECRET=token_urlsafe(48),
                          ADMIN_TEACHER_IDS="", SESSION_COOKIE_SECURE="1",
                          SEED_DEMO_DATA="1", ALLOW_DEMO_LOGIN="1").items():
        monkeypatch.setenv(key,value)
    rate_limit.reset()
    app = create_app()
    ensure_startup_seed()
    def post(client, path, data, expected=200):
        response = client.post("/api/"+path,json=data,headers={"X-CSRF-Token":client.cookies.get("csrf_token","")})
        assert response.status_code == expected, (path,response.status_code)
        return response.json()
    def login(client,name,password):
        return post(client,"auth/login",dict(username=name,password=password,role="teacher"))
    def activate(admin,client,name,duty):
        invitation = post(admin,"trial/invite",dict(username=name,duty=duty,college="合成学院"))
        password = token_urlsafe(30)
        post(client,"trial/activate",dict(**invitation,password=password))
        login(client,name,password)
        assert all(cookie.secure for cookie in client.cookies.jar)
    url = "https://testserver"
    with TestClient(app,base_url=url) as admin:
        teacher = TestClient(app,base_url=url)
        reviewer = TestClient(app,base_url=url)
        login(admin,"trialadmin",admin_pwd)
        activate(admin,teacher,"demo-one","teacher")
        activate(admin,reviewer,"demo-two","reviewer")
        def rows():
            response = teacher.get("/api/teacher/workload?year=2025")
            assert response.status_code == 200
            return response.json()["rows"]
        assert not rows()
        item = post(teacher,"teacher/claims",dict(title="合成测试", work_key="TEST", occurred="2025-02-01",
                    category="high_excellent", competition_type="high_discipline", level="省级",
                    award="第一顺位奖", advisors=[dict(teacher_id="demo-one", percent=100)]))
        assert not rows()
        post(reviewer, "teacher/claims/"+str(item["id"]),dict(action="approve",version=1))
        assert len(rows()) == 1 and rows()[0]["eligible"]
        assert teacher.get("/api/teacher/workload?year=2025&teacher_id=demo-two").status_code == 403
        csv_path = "/api/teacher/workload/export.csv?year=2025"
        assert teacher.get(csv_path+"&teacher_id=demo-two").status_code == 403
        import csv
        row, = csv.DictReader(teacher.get(csv_path).content.decode("utf-8-sig").splitlines())
        assert row["table_id"] == "T6" and float(row["points"]) == rows()[0]["points"] == 24
        verify_reports(admin, teacher, reviewer, post, monkeypatch)
        assert len(rows()) == 1
        verify_trial_management(app, url, admin, reviewer, post)
        post(admin, "trial/accounts/move", dict(username="demo-one", college="合成新院"))
        assert teacher.get("/api/teacher/workload?year=2025").status_code == 401
        migrated = admin.get("/api/teacher/workload/summary?year=2025").json()
        assert migrated["points"] == 24 and migrated["projects"] == 1
        assert migrated["colleges"] == [dict(college=None, projects=1, points=24)]
        assert reviewer.get("/api/teacher/workload/summary?year=2025").json()["teachers"] == []
    rate_limit.reset()


def verify_trial_management(app, url, admin, reviewer, post):
    from sqlalchemy import select
    from db import models as m
    from db.session import session_scope

    user = TestClient(app, base_url=url)
    invite = dict(username="test-reissue", duty="teacher", college="合成甲院")
    first = post(admin, "trial/invite", invite)
    post(admin, "trial/invite/reissue", dict(username=invite["username"]), 409)
    with session_scope() as db:
        uid = db.scalar(select(m.User.id).where(m.User.username == invite["username"]))
        db.get(m.TrialAccess, uid).expires = 0
    password = token_urlsafe(28)
    post(user, "trial/activate", dict(**first,password=password), 400)
    second = post(admin, "trial/invite/reissue", dict(username=invite["username"]))
    assert first["code"] != second["code"]
    post(user, "trial/activate", dict(**first,password=password), 400)
    post(user, "trial/activate", dict(**second,password=password))
    post(user, "trial/activate", dict(**second,password=password), 400)
    login = dict(username=invite["username"], password=password, role="teacher")
    assert post(user, "auth/login", login)["user_id"] == uid
    post(reviewer, "trial/accounts/disable", dict(username=invite["username"]), 403)
    post(admin, "trial/accounts/disable", dict(username=invite["username"]))
    assert user.get("/api/auth/me").status_code == 401
    assert user.get("/api/teacher/workload?year=2025").status_code == 401
    post(user, "auth/login", login, 401)
    post(admin, "trial/invite/reissue", dict(username=invite["username"]), 409)

    account = post(admin, "trial/invite", dict(username="test-review-move", duty="reviewer", college="合成甲院"))
    post(user, "trial/activate", dict(**account,password=password))
    login = dict(username=account["username"], password=password, role="teacher")
    before = post(user, "auth/login", login)
    summary_url = "/api/teacher/workload/summary"
    params = {"year": 2026, "college": "合成甲院"}
    assert user.get(summary_url, params=params).status_code == 200
    post(admin, "trial/accounts/move", dict(username=account["username"], college="合成乙院"))
    assert user.get(summary_url, params=params).status_code == 401
    after = post(user, "auth/login", login)
    assert (after["user_id"], after["teacher_id"], after["college"], after["scope"]) == (
        before["user_id"], before["teacher_id"], "合成乙院", "学院")
    assert user.get(summary_url, params=params).status_code == 403
    assert user.get(summary_url, params=dict(params,college="合成乙院")).status_code == 200

    lead = post(admin, "trial/invite", dict(username="test-leader-move", duty="leader", college="合成甲院",
                                            org="SYN-A", campuses=["甲区"]))
    post(user, "trial/activate", dict(**lead,password=password))
    login = dict(username=lead["username"], password=password, role="student")
    identity = post(user, "auth/login", login)
    with session_scope() as db:
        for org in ("SYN-A", "SYN-B"):
            db.add(m.QualityWeek(org=org, monday="2026-12-07", author=identity["user_id"], assignments=[
                dict(account=lead["username"], title=org, campus="甲区"),
                dict(account="other-synthetic", title="他人合成任务", campus="甲区")]))
    quality_url = "/api/student/quality"
    assert len(user.get(quality_url).json()["items"]) == 2
    move = dict(username=lead["username"], college="合成乙院", org="SYN-B", campuses=["甲区"])
    assert post(admin, "trial/accounts/move", move)["duty"] == "member"
    assert user.get(quality_url).status_code == 401
    assert post(user, "auth/login", login)["student_id"] == identity["student_id"]
    quality = user.get(quality_url).json()
    assert quality["org"] == "SYN-B" and not quality["leader"]
    assert [item["title"] for item in quality["items"]] == ["SYN-B"]


def verify_reports(admin, owner, reviewer, post, monkeypatch):
    """同一组试用身份经真实路由办理，不绕过授权、CSRF 或校级复核。"""
    from base64 import b64decode
    from datetime import timedelta
    from io import BytesIO
    from openpyxl import load_workbook
    from api.routers import reports

    stamp = reports.DEADLINE - timedelta(days=1)
    monkeypatch.setattr(reports, "now", lambda: stamp)
    grant = dict(username="demo-one", unit="学工", form="2-4")
    batch = dict(unit="学工", form="2-4", publicized=True,
                 items=[dict(code="SYN-1", title="合成活动", occurred="2026-12-20")])
    post(owner, "reports", batch, 403)
    post(admin, "trial/report-grant", dict(grant, enabled=True))
    assert owner.post("/api/reports", json=batch).status_code == 403
    post(owner, "reports", dict(batch, unit="团委"), 403)
    post(owner, "reports", dict(batch, publicized=False), 422)
    export = dict(action="export", confirmed_end="2026-12-31")
    for i in range(2):
        batch["items"][0]["code"] = f"SYN-{i}"
        path = "reports/" + post(owner, "reports", batch)["id"]
        assert owner.get("/api/reports").json()[0]["supplement"] == bool(i)
        assert reviewer.get("/api/reports").json() == []
        post(reviewer, path, dict(action="approve"), 403)
        post(owner, path, export, 409)
        post(admin, path, dict(action="approve"))
        post(admin, "trial/report-grant", dict(grant, enabled=False))
        post(owner, path, export, 403)
        post(admin, "trial/report-grant", dict(grant, enabled=True))
        post(owner, path, dict(action="export", confirmed_end="2026-12-01"), 422)
        book = load_workbook(BytesIO(b64decode(post(owner, path, export)["xlsx"])))
        assert book.sheetnames == ["正常", "待补报"]
        assert list(book.worksheets[i].values) == [("联系函表号","成果名称","数量"),("2-4","合成活动",1)]
        assert book.worksheets[1-i].max_row == 1
        book.close()
        assert owner.get("/api/reports").json()[0]["submitted"] is None
        post(owner, path, dict(action="submitted"))
        post(owner, path, dict(action="submitted"), 409)
        stamp += timedelta(hours=1)

    # 另一表首次申报已过截止时间。清单提示须与导出页一致。
    stamp = reports.DEADLINE + timedelta(seconds=1)
    post(admin, "trial/report-grant", dict(grant, unit="双创", form="1-1", enabled=True))
    batch["items"][0]["code"] = "SYN-LATE"
    path = "reports/" + post(owner, "reports", dict(batch, unit="双创", form="1-1"))["id"]
    assert admin.get("/api/reports").json()[0]["supplement"] is True
    post(admin, path, dict(action="approve"))
    book = load_workbook(BytesIO(b64decode(post(owner, path, export)["xlsx"])))
    assert book["正常"].max_row == 1 and book["待补报"]["C2"].value == 1
    book.close()

    transfer = dict(outgoing="demo-one", incoming="demo-two", unit="双创", form="1-1")
    post(reviewer, "reports/handoff", transfer, 403)
    assert post(admin, "reports/handoff", transfer)["transferred"] == 1
    post(admin, "reports/handoff", transfer, 409)
    assert all(row["unit"] == "学工" for row in owner.get("/api/reports").json())
    moved, = reviewer.get("/api/reports").json()
    assert moved["state"] == "exported" and moved["id"] == path.split("/")[1]
    post(owner, path, export, 403)
    post(owner, "reports", dict(batch, unit="双创", form="1-1"), 403)
    post(reviewer, path, dict(action="submitted"))
    assert reviewer.get("/api/reports").json() == []
    assert reviewer.get(f"/api/{path}/archive.xlsx").status_code == 403
    trace = admin.get(f"/api/{path}/history").json()
    assert (trace["original_owner"], trace["owner"]) == ("demo-one", "demo-two")
    assert "report.handoff" in [event["action"] for event in trace["events"]]

    def department_statistics():
        rows = admin.get("/api/reports/statistics?year=2026").json()
        return next(row for row in rows if row["unit"] == "双创")

    original_file = admin.get(f"/api/{path}/archive.xlsx").content
    assert department_statistics()["reported_items"] == 1
    correction = dict(username="demo-two", reason="核对后替换活动名称并补齐漏项", items=[
        dict(batch["items"][0], title="合成更正活动"),
        dict(batch["items"][0], code="SYN-NEW", title="合成补齐活动"),
    ])
    post(reviewer, f"{path}/correction", correction, 403)
    post(admin, f"{path}/correction", dict(correction, username="demo-one"), 422)
    fresh = "reports/" + post(admin, f"{path}/correction", correction)["id"]
    post(admin, f"{path}/correction", correction, 409)
    post(admin, fresh, dict(action="approve"), 409)
    post(reviewer, fresh, dict(action="publicize"))
    post(reviewer, fresh, dict(action="approve"), 403)
    post(admin, fresh, dict(action="approve"))
    book = load_workbook(BytesIO(b64decode(post(reviewer, fresh, export)["xlsx"])))
    assert book.sheetnames == ["正常", "待补报", "更正说明"]
    assert {row[1] for row in list(book["待补报"].values)[1:]} == {"合成更正活动", "合成补齐活动"}
    assert book["更正说明"]["B4"].value == path.split("/")[1]
    book.close()
    assert department_statistics()["reported_items"] == 1
    assert department_statistics()["pending_batches"] == 1
    post(reviewer, fresh, dict(action="submitted"))
    post(reviewer, fresh, dict(action="submitted"), 409)
    assert department_statistics()["reported_items"] == 2
    assert department_statistics()["reported_batches"] == 1
    post(admin, f"{path}/correction", correction, 409)
    archived = admin.get(f"/api/{path}/archive.xlsx").content
    for contents in (original_file, archived):
        book = load_workbook(BytesIO(contents))
        assert book["待补报"]["B2"].value == "合成活动"
        assert "更正说明" not in book.sheetnames
        book.close()
    void = "reports/" + post(admin, f"{fresh}/correction", dict(correction, items=[], reason="拟整批撤回"))["id"]
    post(reviewer, void, dict(action="publicize"))
    post(admin, void, dict(action="approve"))
    post(reviewer, void, export)
    post(admin, void, dict(action="return"))
    post(reviewer, void, dict(action="submitted"), 409)
    assert department_statistics()["reported_items"] == 2
    assert department_statistics()["pending_batches"] == 0
