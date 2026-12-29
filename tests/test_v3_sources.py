"""生产数据通路回归。所有记录都是测试夹具。"""
import pytest
from api import config, services
from agent import tools_registry, workload_nlu
from tools import workload_tool
from data_access import repository


@pytest.fixture
def production(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SEED_DEMO_DATA", "1")
    monkeypatch.setenv("ALLOW_DEMO_LOGIN", "1")
    def forbidden(*args, **kwargs):
        pytest.fail("production used demo data")
    monkeypatch.setattr(workload_tool, "_seed_projects", forbidden)
    monkeypatch.setattr(workload_nlu, "latest_seed_year", forbidden)


def test_empty_db_never_falls_back(production, monkeypatch):
    assert not config.seed_demo_data() and not config.demo_login_allowed()
    monkeypatch.setattr(repository, "list_guidance_projects", lambda **kw: [])
    assert services.workload_query("T9900001", 2024)["rows"] == []
    result = tools_registry.execute("teacher_workload", {"query": "我的工作量汇总"}, "",
                                    teacher_id="T9900001", role="teacher", scope="学院")
    assert result["ok"] and result["data"]["mode"] == "summary"
    assert len(services.workload_csv("T9900001", 2024)[1].splitlines()) == 1


def test_only_reviewed_records(production, monkeypatch):
    def projects(year, teacher_id):
        assert year == 2024 and teacher_id == "T9900001"
        return [dict(id=i, year=year, source=src, title="=1+1", advisors=[
            dict(teacher_id=teacher_id, share=1, order=1, is_first=True)])
            for i, src in enumerate(("seed", None, "pending", "approved"))]
    monkeypatch.setattr(repository, "list_guidance_projects", projects)
    rows = services.workload_query("T9900001", 2024)["rows"]
    assert [r["project_id"] for r in rows] == [3]
    assert b"'=1+1" in services.workload_csv("T9900001", 2024)[1]
