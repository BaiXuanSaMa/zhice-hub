# -*- coding: utf-8 -*-
"""C2 API 测试：认证 / CSRF / RBAC / 越权 / SSE / 匿名 / 管理员 / 政策 / 上传 / 健康。

运行：`pytest tests/test_api.py -q`（离线 SQLite，复用 conftest 的 db_engine fixture）。
"""
from __future__ import annotations

import io
import json
import re
import time
from datetime import date

import pytest
from fastapi.testclient import TestClient

ADMIN = ("T9900002", "demo123")
TEACHER = ("T9900001", "demo123")
STUDENT_A = ("9900000001", "demo123")
STUDENT_B = ("9900000002", "demo123")

POLICY_MD_V1 = """# 测试办法（2026 年修订）

> 文号：示例〔2026〕99号

## 第一条 总则

- 为规范管理，制定本办法。

## 第二条 计分

| 级别 | 奖项 | 分值 |
| --- | --- | --- |
| 国家级 | 一等奖 | 7 |
| 省级 | 一等奖 | 5 |
"""

POLICY_MD_V2 = POLICY_MD_V1.replace("| 国家级 | 一等奖 | 7 |", "| 国家级 | 一等奖 | 8 |")


@pytest.fixture()
def client(db_engine, monkeypatch):
    """每个测试独立 SQLite + 全新 app 客户端（含启动 seed）。"""
    monkeypatch.setenv("JWT_SECRET", "test-secret-c2-0123456789abcdef0123456789abcdef")
    monkeypatch.setenv("ADMIN_TEACHER_IDS", "T9900002")
    monkeypatch.setenv("TEACHER_DEMO_PASSWORD", "demo123")
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "0")
    monkeypatch.setenv("SSE_PING_SECONDS", "0.05")
    from api import rate_limit

    rate_limit.reset()
    from api.main import app
    from api.seed import ensure_startup_seed

    ensure_startup_seed()
    with TestClient(app) as test_client:
        yield test_client
    rate_limit.reset()


# ---------------------------------------------------------------- helpers

def login(client: TestClient, account: tuple[str, str], role: str = "student") -> dict:
    username, password = account
    response = client.post("/api/auth/login",
                           json={"role": role, "username": username, "password": password})
    assert response.status_code == 200, response.text
    return response.json()


def csrf_header(client: TestClient) -> dict:
    token = client.cookies.get("csrf_token") or ""
    return {"X-CSRF-Token": token}


def login_admin(client: TestClient) -> dict:
    return login(client, ADMIN, "teacher")


def login_teacher(client: TestClient) -> dict:
    return login(client, TEACHER, "teacher")


def login_student(client: TestClient, account=STUDENT_A) -> dict:
    return login(client, account, "student")


def _set_cookies(client: TestClient) -> str:
    # login 后响应头 Set-Cookie 用于断言
    return "\n".join(client.headers.get_list("set-cookie")) if hasattr(client, "headers") else ""


def create_policy(client: TestClient, *, doc_no: str = "示例〔2026〕99号",
                  title: str = "测试办法（2026 年修订）", content: str = POLICY_MD_V1,
                  create_new: bool = False, pack: str = "sutuo") -> dict:
    files = {"file": ("policy.md", content.encode("utf-8"), "text/markdown")}
    data = {"pack": pack, "title": title, "doc_no": doc_no,
            "issuer": "测试学院", "effective_date": "2026-01-01"}
    if create_new:
        data["create_new"] = "true"
    response = client.post("/api/policy/documents", files=files, data=data,
                           headers=csrf_header(client))
    return response


def _xlsx_bytes() -> bytes:
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["学期", "课程名称", "学分", "成绩", "是否通过", "课程性质", "课程代码"])
    sheet.append(["2024-2025-1", "高等数学", 3, 88, "是", "必修", "MATH101"])
    sheet.append(["2024-2025-1", "大学英语", 2, 55, "否", "必修", "ENG101"])
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


# ================================================================ 认证 / Cookie / CSRF

def test_login_admin_sets_cookies_and_role_scope(client):
    response = client.post("/api/auth/login",
                           json={"role": "teacher", "username": "T9900002", "password": "demo123"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["role"] == "admin"
    assert body["scope"] == "全校"
    assert body["teacher_id"] == "T9900002"
    cookies = response.headers.get_list("set-cookie")
    joined = "\n".join(cookies)
    assert "campus_session=" in joined and "csrf_token=" in joined
    session_cookie = next(item for item in cookies if item.startswith("campus_session="))
    csrf_cookie = next(item for item in cookies if item.startswith("csrf_token="))
    assert "HttpOnly" in session_cookie
    assert "HttpOnly" not in csrf_cookie


def test_me_requires_login_and_returns_auth_user(client):
    unauthorized = client.get("/api/auth/me")
    assert unauthorized.status_code == 401
    assert unauthorized.json()["error"]["code"] == "AUTH_REQUIRED"
    assert unauthorized.json()["error"]["request_id"]

    login_admin(client)
    me = client.get("/api/auth/me")
    assert me.status_code == 200
    payload = me.json()
    assert set(payload) >= {"user_id", "role", "display_name", "college", "scope",
                            "student_id", "teacher_id"}
    assert payload["role"] == "admin"


def test_login_wrong_password_and_role_mismatch(client):
    """口令错与角色不符对外**同一响应**（401 + 同一文案）。

    role mismatch 从 403 FORBIDDEN 改成 401 AUTH_REQUIRED 是本轮安全修复的一部分：
    403 "该账号无权以所选角色登录" 等于告诉攻击者"这个工号真实存在、角色是教师"，
    是一个可枚举账号的接口。真实原因只进 audit_log（见 tests/test_login_audit.py）。
    """
    wrong = client.post("/api/auth/login",
                        json={"role": "teacher", "username": "T9900002", "password": "bad"})
    assert wrong.status_code == 401
    assert wrong.json()["error"]["code"] == "AUTH_REQUIRED"

    mismatch = client.post("/api/auth/login",
                           json={"role": "student", "username": "T9900002", "password": "demo123"})
    assert mismatch.status_code == 401
    assert mismatch.json()["error"]["code"] == "AUTH_REQUIRED"
    # 文案与口令错逐字一致：不能有任何人能从响应里区分出这两种失败
    assert mismatch.json()["error"]["message"] == wrong.json()["error"]["message"]


def test_logout_requires_csrf_and_clears_session(client):
    login_admin(client)
    no_csrf = client.post("/api/auth/logout")
    assert no_csrf.status_code == 403
    assert no_csrf.json()["error"]["code"] == "FORBIDDEN"

    ok = client.post("/api/auth/logout", headers=csrf_header(client))
    assert ok.status_code == 204
    assert client.get("/api/auth/me").status_code == 401


def test_csrf_required_for_authenticated_writes(client):
    login_admin(client)
    body = {"run_id": "run-1", "rating": 5, "comment": "很好"}
    response = client.post("/api/feedback", json=body)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "FORBIDDEN"
    ok = client.post("/api/feedback", json=body, headers=csrf_header(client))
    assert ok.status_code == 204


# ================================================================ RBAC 与 403 审计

def test_csrf_failure_writes_audit(client):
    login_admin(client)
    denied = client.post("/api/feedback", json={"run_id": "r1", "rating": 5})
    assert denied.status_code == 403
    audit = client.get("/api/admin/audit?limit=100").json()["items"]
    assert "csrf.deny" in [item["action"] for item in audit]


def test_student_cannot_access_admin_and_audit_written(client):
    login_student(client)
    response = client.get("/api/admin/runs")
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "FORBIDDEN"

    client.post("/api/auth/logout", headers=csrf_header(client))
    login_admin(client)
    audit = client.get("/api/admin/audit?limit=100").json()["items"]
    actions = [item["action"] for item in audit]
    assert "rbac.deny" in actions


def test_teacher_cannot_publish_policy_and_role_guard(client):
    login_teacher(client)
    response = client.post("/api/policy/versions/1/publish", headers=csrf_header(client))
    assert response.status_code == 403
    student_profile = client.get("/api/student/profile")
    assert student_profile.status_code == 403


def test_admin_can_access_admin_endpoints(client):
    login_admin(client)
    for path in ("/api/admin/eval/summary", "/api/admin/runs", "/api/admin/audit"):
        response = client.get(path)
        assert response.status_code == 200, (path, response.text)
    summary = client.get("/api/admin/eval/summary").json()
    assert set(summary) >= {"retrieval", "answers", "workload", "latency", "cost", "generated_at"}


# ================================================================ CR-06 数据范围

def test_workload_scope_teacher_self_forbidden_other(client):
    login_teacher(client)
    own = client.get("/api/teacher/workload?year=2024")
    assert own.status_code == 200, own.text
    assert own.json()["teacher_id"] == "T9900001"

    denied = client.get("/api/teacher/workload?year=2024&teacher_id=T9900002")
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "FORBIDDEN"

    login_admin(client)
    other = client.get("/api/teacher/workload?year=2024&teacher_id=T9900003")
    assert other.status_code == 200
    assert other.json()["teacher_id"] == "T9900003"


def test_student_import_rejects_other_student_id(client):
    login_student(client, STUDENT_A)
    files = {"file": ("transcript.xlsx", _xlsx_bytes(),
                      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
    denied = client.post("/api/student/import", files=files,
                         data={"student_id": "9900000002"}, headers=csrf_header(client))
    assert denied.status_code == 403

    login_admin(client)
    audit = client.get("/api/admin/audit?limit=100").json()["items"]
    assert "student.import.deny" in [item["action"] for item in audit]


def test_student_import_own_transcript(client):
    login_student(client, STUDENT_A)
    files = {"file": ("transcript.xlsx", _xlsx_bytes(),
                      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
    response = client.post("/api/student/import", files=files,
                           data={"student_id": "9900000001"}, headers=csrf_header(client))
    assert response.status_code == 200, response.text
    summary = response.json()
    assert summary["student_id"] == "9900000001"
    assert summary["course_count"] == 2


REPLY_BATCH = {
    "results": [{
        "student_id": "9900000001", "name": "示例学生01", "item_text": "读书笔记",
        "verdict": "warn", "credits": 0.2, "detail": "按规则应认定 0.2 分",
        "reasons": ["缺证明材料：需提供原件复印件"], "clause": "附件2 表2",
        "item_id": "arts_reading", "declared": 0.2, "legacy_credits": None,
        "proof": "读书笔记原件",
    }],
    "counts": {"pass": 0, "warn": 1, "reject": 0}, "total": 1,
}


def test_teacher_replies_cross_college_forbidden_and_audited(client):
    """C2-01：教师 A（示例学院）不能为其他学院学生的 batch 生成回复。"""
    login_teacher(client)
    own = client.post("/api/teacher/replies",
                      json={"batch": REPLY_BATCH, "only_failed": True},
                      headers=csrf_header(client))
    assert own.status_code == 200, own.text
    assert len(own.json()["items"]) == 1

    client.post("/api/auth/logout", headers=csrf_header(client))
    login(client, ("T9900003", "demo123"), "teacher")  # 示例第二学院
    denied = client.post("/api/teacher/replies",
                         json={"batch": REPLY_BATCH, "only_failed": True},
                         headers=csrf_header(client))
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "FORBIDDEN"

    client.post("/api/auth/logout", headers=csrf_header(client))
    login_admin(client)
    actions = [item["action"] for item in
               client.get("/api/admin/audit?limit=100").json()["items"]]
    assert "teacher.replies.deny" in actions


def test_teacher_without_college_scope_is_empty(client, db_engine):
    """C2-02：教师 college 为空时 fail-closed 返回空，不得看到全校数据。"""
    from api import security as api_security
    from db import models as m
    from db.session import session_scope

    with session_scope() as session:
        session.add(m.Teacher(teacher_id="T_NOCOLLEGE", name="未分配学院教师",
                              college=None, scope="学院"))
        session.add(m.User(id="u-T_NOCOLLEGE", role="teacher", username="T_NOCOLLEGE",
                           password_hash=api_security.hash_password("demo123"),
                           display_name="未分配学院教师", teacher_id="T_NOCOLLEGE",
                           status="active"))
    login(client, ("T_NOCOLLEGE", "demo123"), "teacher")
    overview = client.get("/api/teacher/overview")
    assert overview.status_code == 200, overview.text
    assert overview.json()["rows"] == []
    assert overview.json()["counts"] == {"ok": 0, "watch": 0, "risk": 0}

    denied = client.post("/api/teacher/replies",
                         json={"batch": REPLY_BATCH, "only_failed": True},
                         headers=csrf_header(client))
    assert denied.status_code == 403


def test_teacher_review_college_scope(client):
    login_teacher(client)
    payload = {
        "rows": [{"student_id": "X1", "name": "外院学生", "college": "化学工程学院",
                  "item": "读书笔记", "credits": 0.2, "module": "arts",
                  "evidence": "复印件"}],
        "headers": [],
    }
    denied = client.post("/api/teacher/review", json=payload, headers=csrf_header(client))
    assert denied.status_code == 403

    payload["rows"][0]["college"] = "示例学院"
    payload["rows"][0]["student_id"] = "9900000001"
    allowed = client.post("/api/teacher/review", json=payload, headers=csrf_header(client))
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["batch"]["total"] == 1

    # 新口径 fail-closed：行里写一个“本院”的 college 也不能让未知学号通过
    payload["rows"][0]["student_id"] = "X-NOT-EXIST"
    unknown = client.post("/api/teacher/review", json=payload, headers=csrf_header(client))
    assert unknown.status_code == 403


# ================================================================ 匿名 / 限流

def test_anonymous_allowed_intent_returns_answer(client):
    response = client.post("/api/chat", json={"message": "选课有什么规则"})
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["answer"]
    assert payload["session_id"] == ""


def test_anonymous_personal_intent_returns_login_hint_200(client):
    response = client.post("/api/chat", json={"message": "我还差多少学分毕业"})
    assert response.status_code == 200
    payload = response.json()
    assert response.json()["answer"].startswith("请先登录")
    assert payload["used_llm"] is False


def test_anonymous_rate_limit_10_per_minute(client):
    statuses = []
    for _ in range(11):
        statuses.append(client.post("/api/chat", json={"message": "我还差多少学分毕业"}).status_code)
    assert statuses[:10] == [200] * 10
    assert statuses[10] == 429
    last = client.post("/api/chat", json={"message": "我还差多少学分毕业"})
    assert last.json()["error"]["code"] == "RATE_LIMITED"


# ================================================================ 登录聊天 / 会话 / IDOR

def test_logged_in_chat_persists_session_and_messages(client):
    login_student(client)
    response = client.post("/api/chat", json={"message": "学生证丢了怎么补办"},
                           headers=csrf_header(client))
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["run_id"]
    assert payload["request_id"]
    session_id = payload["session_id"]
    assert session_id

    sessions = client.get("/api/chat/sessions").json()["items"]
    assert any(item["id"] == session_id for item in sessions)

    detail = client.get(f"/api/chat/sessions/{session_id}")
    assert detail.status_code == 200
    messages = detail.json()["messages"]
    assert [item["role"] for item in messages][:2] == ["user", "assistant"]


def test_chat_session_idor_forbidden(client):
    login_student(client, STUDENT_A)
    created = client.post("/api/chat", json={"message": "学生证丢了怎么补办"},
                          headers=csrf_header(client)).json()
    session_id = created["session_id"]
    client.post("/api/auth/logout", headers=csrf_header(client))

    login_student(client, STUDENT_B)
    denied = client.get(f"/api/chat/sessions/{session_id}")
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "FORBIDDEN"


def test_feedback_saved(client):
    login_student(client)
    chat = client.post("/api/chat", json={"message": "学生证丢了怎么补办"},
                       headers=csrf_header(client)).json()
    response = client.post("/api/feedback",
                           json={"run_id": chat["run_id"], "rating": 5, "comment": "ok"},
                           headers=csrf_header(client))
    assert response.status_code == 204


# ================================================================ SSE（CR-07）

def _sse_events(text: str) -> list[str]:
    return re.findall(r"^event: (\w+)$", text, flags=re.MULTILINE)


def test_sse_stream_order_and_headers(client):
    response = client.post("/api/chat/stream", json={"message": "素拓学分怎么算"})
    assert response.status_code == 200, response.text
    assert "text/event-stream" in response.headers.get("content-type", "")
    text = response.text
    names = _sse_events(text)
    assert names and names[0] == "meta"
    assert names[-1] == "done"
    assert "error" not in names
    assert "request_id" in text
    assert ("no-cache" in response.headers.get("cache-control", "")
            or "no" in response.headers.get("x-accel-buffering", ""))
    payload = json.loads(text.split("event: meta\ndata: ", 1)[1].split("\n\n", 1)[0])
    assert payload["request_id"]


def test_sse_anonymous_personal_intent_login_hint(client):
    response = client.post("/api/chat/stream", json={"message": "我还差多少学分毕业"})
    assert response.status_code == 200
    text = response.text
    assert "event: meta" in text and "event: done" in text
    assert "请先登录" in text


def test_sse_error_terminates_without_done(client, monkeypatch):
    import api.sse as sse_module

    def fake_events(kwargs, request_id, session_id):
        yield {"event": "meta", "data": {"request_id": request_id, "run_id": "r1",
                                         "session_id": "", "intent": "sutuo_rules",
                                         "intent_label": "规则"}}
        yield {"event": "error", "data": {"code": "LLM_UNAVAILABLE", "message": "模型不可用"}}
        yield {"event": "done", "data": {"answer": "不应出现"}}

    monkeypatch.setattr(sse_module, "service_events", fake_events)
    response = client.post("/api/chat/stream", json={"message": "素拓学分怎么算"})
    text = response.text
    assert "event: meta" in text and "event: error" in text
    assert text.index("event: error") > text.index("event: meta")
    assert "event: done" not in text


def test_sse_heartbeat_ping(client, monkeypatch):
    import api.sse as sse_module

    def slow_events_ok(kwargs, request_id, session_id):
        time.sleep(0.2)
        yield {"event": "meta", "data": {"request_id": request_id, "run_id": "r1",
                                         "session_id": "", "intent": "sutuo_rules",
                                         "intent_label": "规则"}}
        yield {"event": "done", "data": {"answer": "ok", "tool_result": {},
                                         "suggested": [], "used_llm": False, "reflect": {}}}

    monkeypatch.setattr(sse_module, "service_events", slow_events_ok)
    response = client.post("/api/chat/stream", json={"message": "素拓学分怎么算"})
    assert ": ping" in response.text
    assert "event: done" in response.text


def test_sse_client_abort_keeps_server_alive(client):
    with client.stream("POST", "/api/chat/stream", json={"message": "素拓学分怎么算"}) as response:
        assert response.status_code == 200
        iterator = response.iter_text()
        next(iterator)
    assert client.get("/healthz").status_code == 200


# ================================================================ 学生端

def test_student_endpoints(client):
    login_student(client, STUDENT_A)
    profile = client.get("/api/student/profile")
    assert profile.status_code == 200, profile.text
    payload = profile.json()
    assert set(payload) >= {"student", "sutuo", "academic"}
    assert payload["student"]["student_id"] == "9900000001"

    sutuo = client.get("/api/student/sutuo").json()
    assert set(sutuo) == {"diagnosis", "plan"}

    academic = client.get("/api/student/academic").json()
    assert "progress" in academic


# ================================================================ 教师端

def test_teacher_workload_rules_simulate_export(client):
    login_teacher(client)
    rules = client.get("/api/teacher/workload/rules")
    assert rules.status_code == 200
    assert "tables" in rules.json()

    workload = client.get("/api/teacher/workload?year=2024")
    assert workload.status_code == 200
    payload = workload.json()
    assert set(payload) >= {"teacher_id", "year", "total", "rows", "limits", "counts"}

    simulate = client.post("/api/teacher/workload/simulate", json={
        "category": "high_excellent",
        "competition_type": "top_competition",
        "level": "省级",
        "award": "一等奖",
        "advisors": [{"teacher_id": "T9900001", "order": 1, "share": 1.0}],
    }, headers=csrf_header(client))
    assert simulate.status_code == 200, simulate.text
    assert "distribution" in simulate.json()

    export = client.get("/api/teacher/workload/export.csv?year=2024")
    assert export.status_code == 200
    assert "text/csv" in export.headers.get("content-type", "")
    assert "project_id" in export.text


def test_teacher_review_replies_summarize_rules(client):
    login_teacher(client)
    review = client.post("/api/teacher/review", json={
        "rows": [{"student_id": "9900000001", "name": "示例学生01", "college": "示例学院",
                  "item": "读书笔记", "credits": 0.2, "module": "arts", "evidence": "复印件"}],
        "headers": [],
    }, headers=csrf_header(client))
    assert review.status_code == 200, review.text
    batch = review.json()["batch"]
    assert batch["total"] == 1

    replies = client.post("/api/teacher/replies",
                          json={"batch": batch, "only_failed": True}, headers=csrf_header(client))
    assert replies.status_code == 200
    assert isinstance(replies.json()["items"], list)

    summarize = client.post("/api/teacher/summarize",
                            files={"files": ("note.md", "# 材料\n本年度共 12 项活动。".encode("utf-8"),
                                             "text/markdown")},
                            data={"title": "测试综述"}, headers=csrf_header(client))
    assert summarize.status_code == 200, summarize.text
    assert summarize.json()["text"]
    assert isinstance(summarize.json()["outline"], list)

    rules = client.get("/api/teacher/rules?query=团队")
    assert rules.status_code == 200
    assert set(rules.json()) >= {"explain", "catalog"}


def test_teacher_overview_returns_rows(client):
    login_teacher(client)
    response = client.get("/api/teacher/overview")
    assert response.status_code == 200
    payload = response.json()
    assert set(payload) >= {"rows", "counts", "avg_earned"}


# ================================================================ 政策平台（CR-04/CR-05）

def test_policy_create_duplicate_and_versions(client):
    login_admin(client)
    created = create_policy(client)
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["document_id"] and body["version_id"]
    assert "diff" in body and "warnings" in body

    duplicate = create_policy(client)
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] in ("POLICY_DOC_EXISTS", "CONFLICT")

    versions = client.get(f"/api/policy/documents/{body['document_id']}/versions")
    assert versions.status_code == 200
    assert versions.json()["total"] >= 1


def test_policy_no_doc_no_requires_create_new(client):
    login_admin(client)
    first = create_policy(client, doc_no="", title="无文号测试办法")
    assert first.status_code == 201, first.text
    duplicate = create_policy(client, doc_no="", title="无文号测试办法")
    assert duplicate.status_code == 409
    forced = create_policy(client, doc_no="", title="无文号测试办法", create_new=True)
    assert forced.status_code == 201


def test_policy_add_version_diff_publish_search_rollback(client):
    login_admin(client)
    created = create_policy(client).json()
    document_id, version1 = created["document_id"], created["version_id"]
    # 回滚目标必须是已发布/已归档版本：先把 v1 发布，再发 v2（v1 自动归档）
    published_v1 = client.post(f"/api/policy/versions/{version1}/publish",
                               headers=csrf_header(client))
    assert published_v1.status_code == 200, published_v1.text

    files = {"file": ("policy_v2.md", POLICY_MD_V2.encode("utf-8"), "text/markdown")}
    new_version = client.post(f"/api/policy/documents/{document_id}/versions",
                              files=files, data={"version_label": "2026.2"},
                              headers=csrf_header(client))
    assert new_version.status_code == 201, new_version.text
    version2 = new_version.json()["version_id"]

    diff = client.get(f"/api/policy/versions/{version2}/diff")
    assert diff.status_code == 200, diff.text
    assert set(diff.json()) >= {"added", "removed", "changed", "table_changes", "affected_packs"}

    published = client.post(f"/api/policy/versions/{version2}/publish", headers=csrf_header(client))
    assert published.status_code == 200, published.text
    assert published.json().get("current_version_id") == version2

    search = client.get("/api/policy/search?q=国家级一等奖&version=published")
    assert search.status_code == 200, search.text
    assert set(search.json()) >= {"hits", "citations"}

    client.post("/api/auth/logout", headers=csrf_header(client))
    login_teacher(client)
    denied = client.get("/api/policy/search?q=测试&version=archived")
    assert denied.status_code == 403
    allowed = client.get("/api/policy/search?q=测试&version=published")
    assert allowed.status_code == 200

    client.post("/api/auth/logout", headers=csrf_header(client))
    login_admin(client)
    rollback = client.post(f"/api/policy/documents/{document_id}/rollback",
                           json={"target_version_id": version1}, headers=csrf_header(client))
    assert rollback.status_code == 200, rollback.text


def test_policy_upload_validation(client):
    login_admin(client)
    bad_ext = client.post("/api/policy/documents",
                          files={"file": ("policy.txt", b"hello", "text/plain")},
                          data={"pack": "sutuo", "title": "x"},
                          headers=csrf_header(client))
    assert bad_ext.status_code == 422
    assert bad_ext.json()["error"]["code"] == "VALIDATION_ERROR"

    no_file = client.post("/api/policy/documents", data={"pack": "sutuo", "title": "x"},
                          headers=csrf_header(client))
    assert no_file.status_code == 422


def test_policy_upload_mime_mismatch(client):
    login_admin(client)
    response = client.post("/api/policy/documents",
                           files={"file": ("policy.md", b"# x", "image/png")},
                           data={"pack": "sutuo", "title": "x"},
                           headers=csrf_header(client))
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_policy_unauthenticated_forbidden(client):
    response = client.get("/api/policy/documents")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTH_REQUIRED"


# ================================================================ 健康 / 指标 / OpenAPI

def test_health_ready_metrics(client):
    health = client.get("/healthz")
    assert health.status_code == 200
    assert health.json()["status"] in ("ok", "healthy", "up")

    # 公网口径：只回 status，不泄露 db/vector/policy_index 明细
    ready = client.get("/readyz")
    assert ready.status_code == 200, ready.text
    assert set(ready.json().keys()) == {"status"}
    assert ready.json()["status"] == "ok"

    # 本机口径：回环地址 + ?detail=1 才给明细。
    # 注意 TestClient 默认 request.client 是 ("testclient", 50000)（非回环），
    # 所以必须显式构造一个 127.0.0.1 的客户端，否则测不到明细分支。
    loopback = TestClient(client.app, client=("127.0.0.1", 12345))
    detail = loopback.get("/readyz?detail=1")
    assert detail.status_code == 200, detail.text
    payload = detail.json()
    assert payload["status"] == "ok"
    assert payload["vector"]["dim"] == 1024
    assert payload["vector"]["enabled"] is False
    assert payload["vector"]["ready"] is True
    # 连接串与异常原文不得出现在明细里
    assert "url" not in payload["db"]

    metrics = client.get("/metrics")
    assert metrics.status_code == 200
    assert "# HELP" in metrics.text


def test_openapi_and_error_envelope(client):
    openapi = client.get("/openapi.json")
    assert openapi.status_code == 200
    paths = openapi.json()["paths"]
    for path in ("/api/auth/login", "/api/chat", "/api/chat/stream", "/api/teacher/workload",
                 "/api/policy/documents", "/api/admin/runs", "/healthz"):
        assert path in paths

    missing = client.get("/api/does-not-exist")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "NOT_FOUND"

# ================================================================ 补充边界

def test_upload_too_large_returns_413(client, monkeypatch):
    login_admin(client)
    monkeypatch.setenv("UPLOAD_MAX_MB", "0.001")
    big = ("# 测试\n\n## 第一条 总则\n\n- " + "x" * 3000 + "\n").encode("utf-8")
    response = client.post("/api/policy/documents",
                           files={"file": ("policy.md", big, "text/markdown")},
                           data={"pack": "sutuo", "title": "大文件"},
                           headers=csrf_header(client))
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_admin_bootstrap_env_creates_admin(client, monkeypatch):
    monkeypatch.setenv("ADMIN_BOOTSTRAP_USERNAME", "root_admin")
    monkeypatch.setenv("ADMIN_BOOTSTRAP_PASSWORD", "Root-Pass-2026")
    from api.seed import ensure_auth_seed

    ensure_auth_seed()
    response = client.post("/api/auth/login",
                           json={"role": "admin", "username": "root_admin",
                                 "password": "Root-Pass-2026"})
    assert response.status_code == 200, response.text
    assert response.json()["role"] == "admin"
    assert response.json()["scope"] == "全校"


def test_production_jwt_secret_required_and_weak_rejected(monkeypatch):
    """C2-03：生产环境时缺失/过短/占位 JWT_SECRET 必须拒绝启动。

    注意：生产还要求至少有一个管理员入口（ADMIN_TEACHER_IDS 或 ADMIN_BOOTSTRAP_*），
    否则会先被"没有任何管理员入口"那条拦下——所以这里显式给一个 ADMIN_TEACHER_IDS，
    让每条断言都精确命中"密钥"这一条规则，而不是碰巧被别的规则拒掉。
    """
    from api import config

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("ADMIN_TEACHER_IDS", "T9900002")
    monkeypatch.delenv("ADMIN_BOOTSTRAP_USERNAME", raising=False)
    monkeypatch.delenv("ADMIN_BOOTSTRAP_PASSWORD", raising=False)
    for name in ("JWT_SECRET", "SESSION_SECRET"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        config.validate_startup_security()
    with pytest.raises(RuntimeError):
        config.jwt_secret()

    monkeypatch.setenv("JWT_SECRET", "short-secret")
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        config.validate_startup_security()

    # 整串占位
    monkeypatch.setenv("JWT_SECRET", "campus-agent-dev-insecure-secret-change-me")
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        config.validate_startup_security()

    # 占位词 + 凑够 32 字节：子串匹配才拦得住（原实现只比整串，这条会漏）
    monkeypatch.setenv("JWT_SECRET", "your-secret-key-0123456789abcdefghij")
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        config.validate_startup_security()

    monkeypatch.setenv("JWT_SECRET", "prod-" + "x" * 40)
    config.validate_startup_security()
    assert config.jwt_secret().startswith("prod-")


def test_create_app_refuses_startup_without_secret_in_production(monkeypatch):
    """C2-03：生产环境缺 JWT_SECRET 时 create_app 直接拒绝启动。"""
    monkeypatch.setenv("APP_ENV", "production")
    for name in ("JWT_SECRET", "SESSION_SECRET"):
        monkeypatch.delenv(name, raising=False)
    from api.main import create_app

    with pytest.raises(RuntimeError):
        create_app()


def test_dev_jwt_secret_is_per_process_random(monkeypatch):
    """开发/测试环境不得回退公开固定串，改用每进程随机密钥。"""
    from api import config

    monkeypatch.setenv("APP_ENV", "dev")
    for name in ("JWT_SECRET", "SESSION_SECRET"):
        monkeypatch.delenv(name, raising=False)
    first, second = config.jwt_secret(), config.jwt_secret()
    assert first == second
    assert len(first) >= 32
    assert first != "campus-agent-dev-insecure-secret-change-me"


def test_forged_jwt_rejected_401(client):
    """伪造签名的 JWT 不能通过会话校验（C2-03）。"""
    import time as _time

    import jwt as pyjwt

    forged = pyjwt.encode(
        {"sub": "u-T9900002", "role": "admin", "scope": "全校",
         "exp": int(_time.time()) + 3600},
        "forged-secret-not-the-server-key",
        algorithm="HS256",
    )
    response = client.get("/api/auth/me",
                          headers={"Authorization": f"Bearer {forged}"})
    assert response.status_code == 401
    # 带 token 但验签失败 -> AUTH_EXPIRED；完全不带 token 才是 AUTH_REQUIRED。
    # 前端据 code 决定"刷新登录态"还是"跳登录页"，两者不能混为一谈。
    assert response.json()["error"]["code"] == "AUTH_EXPIRED"


def test_anonymous_chat_does_not_persist_sessions(client):
    anonymous = client.post("/api/chat", json={"message": "选课有什么规则"})
    assert anonymous.status_code == 200
    login_student(client, STUDENT_A)
    sessions = client.get("/api/chat/sessions").json()["items"]
    assert sessions == []