"""Verify the shipped synthetic data through the public application routes."""
from fastapi.testclient import TestClient

from api import rate_limit
from api.main import create_app
from policy.seed import seed_policy
from tools import diff_tool, sutuo_tool, workload_tool


def _login(client, role, username):
    response = client.post("/api/auth/login", json={
        "role": role, "username": username, "password": "demo123",
    })
    assert response.status_code == 200
    assert response.json()["role"] == role


def test_demo_data_and_role_boundaries(db_engine):
    rate_limit.reset()
    result = seed_policy()
    assert result["ok"]
    assert result["published"] == 7
    app = create_app()
    with TestClient(app) as student, TestClient(app) as teacher, TestClient(app) as admin:
        assert student.get("/healthz").json()["status"] == "ok"
        assert student.get("/readyz").status_code == 200

        _login(student, "student", "9900000001")
        profile = student.get("/api/student/profile").json()
        assert profile["student"]["name"] == "示例学生01"
        assert student.get("/api/student/academic").status_code == 200
        assert student.get("/api/student/sutuo").status_code == 200
        assert len(student.get("/api/student/catalog").json()) == 37
        search = student.get("/api/policy/search", params={"q": "志愿服务时长"}).json()
        assert any("志愿服务" in value["snippet"] for value in search["citations"])
        assert student.get("/api/teacher/workload/rules").status_code == 403

        _login(teacher, "teacher", "T9900001")
        assert teacher.get("/api/teacher/workload/rules").json()["meta"]["doc_no"] == "DEMO-WORKLOAD"
        simulate = teacher.post(
            "/api/teacher/workload/simulate",
            headers={"X-CSRF-Token": teacher.cookies["csrf_token"]},
            json={
                "category": "high_excellent", "competition_type": "high_discipline",
                "level": "省级", "award": "第一顺位奖",
                "advisors": [{"teacher_id": "T9900001", "order": 1, "share": 1}],
            },
        )
        assert simulate.status_code == 200
        assert simulate.json()["base"]["base_points"] == 24

        _login(admin, "admin", "T9900002")
        assert admin.get("/api/policy/documents").json()["total"] == 7
        assert admin.get("/api/admin/audit").status_code == 200
    rate_limit.reset()


def test_demo_rule_samples():
    assert sutuo_tool.calc_item("practice_volunteer", {"hours": 8})["credits"] == 0.8
    old_score = diff_tool.score_for("practice_volunteer", {"hours": 4})
    assert old_score["old"] == 0.5
    assert old_score["new"] == 0.4
    assert old_score["delta"] == -0.1
    project, = workload_tool.load_projects()
    result = workload_tool.calc_project(project)
    assert result["ok"]
    allocation = workload_tool.distribute(result["base_points"], project["advisors"])
    assert allocation["ok"]
    assert sum(row["points"] for row in allocation["rows"]) == result["base_points"]

