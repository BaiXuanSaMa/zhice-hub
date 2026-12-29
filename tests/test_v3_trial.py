from types import SimpleNamespace
from fastapi import FastAPI
from fastapi.testclient import TestClient
from api import accounts, services
from api.errors import ApiError, api_error_handler
from api.routers import trial
from db import models as m
from db.session import session_scope


def test_activation(db_engine):
    app = FastAPI()
    app.include_router(trial.router)
    app.add_exception_handler(ApiError, api_error_handler)
    admin_dep = next(r for r in trial.router.routes if r.path.endswith("/invite")).dependant.dependencies[0].call
    app.dependency_overrides[admin_dep] = lambda: SimpleNamespace(user_id="admin")
    client = TestClient(app)
    invite = dict(teacher="test-101", student="test-102", reviewer="test-103")
    for duty, name in invite.items():
        r = client.post("/api/trial/invite", json=dict(duty=duty, username=name, college="示例学院"))
        assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
        data = dict(**r.json(), password="Test-Only-Value91")
        assert client.post("/api/trial/activate",json={**data,"duty":"reviewer"}).status_code == 422
        assert client.post("/api/trial/activate",json=data).status_code == 200
        assert client.post("/api/trial/activate",json=data).status_code == 400
        role = "student" if duty=="student" else "teacher"
        auth = accounts.authenticate(name, data["password"], role)
        if duty=="teacher":
            assert auth["scope"]=="本人"
        with session_scope() as session:
            assert session.get(m.TrialAccess,auth["user_id"]).invite_digest is None
    assert services.students_in_scope(SimpleNamespace(role="teacher",scope="本人",college="示例学院"))==[]
