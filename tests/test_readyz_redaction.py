# -*- coding: utf-8 -*-
"""`/readyz` 脱敏回归。

修复前：/readyz 是**无需登录**的公开端点，却直接返回
  * db.url（即使 hide_password，也带着主机/端口/库名/用户名）
  * db.error / vector.error = str(exc)（SQLAlchemy 异常里常含完整 DSN 与驱动栈）
  * policy_index.version（内部索引版本）
对任何扫描器来说，这是一份现成的内网资产清单。

现在的口径：
  * 公网（非回环）：只有 {"status": ok|not_ready}；
  * 回环 + ?detail=1：给明细，但明细里也不再有连接串与异常原文；
  * 非回环却索取明细：403。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(db_engine, monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "test-secret-w1-0123456789abcdef0123456789ab")
    monkeypatch.setenv("ADMIN_TEACHER_IDS", "T9900002")
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "0")
    from api import config

    monkeypatch.setattr(config, "cookie_secure", lambda: False)
    from api.main import app
    from api.seed import ensure_startup_seed

    ensure_startup_seed()
    with TestClient(app) as test_client:
        yield test_client


def _loopback(client: TestClient) -> TestClient:
    """本机回环客户端（TestClient 默认是 ("testclient", 50000)，不算回环）。"""
    return TestClient(client.app, client=("127.0.0.1", 12345))


def _public(client: TestClient) -> TestClient:
    """模拟公网来源：非回环地址。"""
    return TestClient(client.app, client=("203.0.113.9", 443))


# ================================================================ 公网口径

def test_public_readyz_only_returns_status(client):
    response = _public(client).get("/readyz")
    assert response.status_code == 200, response.text
    assert set(response.json().keys()) == {"status"}
    assert response.json()["status"] == "ok"


def test_public_readyz_has_no_connection_string_or_exception_text(client):
    """公网响应里只有 {"status": "ok"}，不可能含任何连接串或异常文本。"""
    text = _public(client).get("/readyz").text
    # 先钉死形状：只有 status 一个字段（这比逐个子串匹配更强）
    assert set(_public(client).get("/readyz").json()) == {"status"}
    lowered = text.lower()
    for leaked in ("sqlite", "postgres", "://", "dialect", "embedding", "pgvector",
                   "traceback", "error", "exception", "policy_clauses", "secret"):
        assert leaked not in lowered, f"公开响应泄露了 {leaked!r}"


def test_public_readyz_detail_query_is_forbidden(client):
    """公网来源索取明细 -> 403，一个字段都不给。

    断言只检错误信封的字段集，不要用 "db" 这种裸子串：
    信封里的 request_id 是随机 hex，偶尔会含有 "db"（实测撞到过 ...29fdb637d），
    那样的断言会在 CI 上偶发红，而且它测的本来就不是"是否泄露了探针明细"。
    """
    response = _public(client).get("/readyz?detail=1")
    assert response.status_code == 403
    body = response.json()["error"]
    assert body["code"] == "FORBIDDEN"
    # 只有统一错误信封的三个字段，没有任何探针数据
    assert set(body) <= {"code", "message", "request_id"}
    # 具体泄漏物逐个点名（比裸 "db" 精确，也不会被随机 id 影响）
    lowered = response.text.lower()
    for leaked in ("sqlite", "postgresql", "://", "dialect", "vector",
                   "policy_index", "policy_clauses", "traceback"):
        assert leaked not in lowered, f"403 响应泄露了 {leaked!r}"


def test_not_ready_still_reports_only_status(client, monkeypatch):
    """db 挂掉时公网也只看到 not_ready + 503，拿不到失败原因。"""
    from api import services

    def boom() -> dict:
        return {"ok": False, "error": "sqlite:///secret/path/campus.db 连接失败" }

    monkeypatch.setattr(services, "db_status", boom)
    response = _public(client).get("/readyz")
    assert response.status_code == 503
    assert response.json() == {"status": "not_ready"}


# ================================================================ 本机明细口径

def test_loopback_detail_returns_full_shape(client):
    response = _loopback(client).get("/readyz?detail=1")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["status"] == "ok"
    assert set(payload) >= {"status", "db", "vector", "policy_index", "time"}
    assert payload["vector"]["dim"] == 1024
    assert payload["vector"]["enabled"] is False
    assert payload["vector"]["ready"] is True


def test_loopback_detail_has_no_url_field(client):
    payload = _loopback(client).get("/readyz?detail=1").json()
    assert "url" not in payload["db"], "db_status 不得再返回连接串"
    assert "error" not in payload["db"] or payload["db"]["ok"]
    text = _loopback(client).get("/readyz?detail=1").text
    assert "://" not in text, "明细里也不该出现连接串"


def test_loopback_without_detail_flag_gives_only_status(client):
    """本机也要显式 ?detail=1，避免反向代理把本机口径透出去。"""
    payload = _loopback(client).get("/readyz").json()
    assert set(payload.keys()) == {"status"}


# ================================================================ services 层单测

def test_db_status_never_returns_url_or_exception(db_engine):
    from api import services

    status = services.db_status()
    assert status["ok"] is True
    assert "url" not in status
    assert set(status) <= {"ok", "dialect"}


def test_db_status_failure_hides_exception(monkeypatch):
    from api import services

    def boom():
        raise RuntimeError("could not connect to sqlite:////var/secret/campus.db")

    monkeypatch.setattr("db.session.get_engine", boom)
    status = services.db_status()
    assert status["ok"] is False
    assert "sqlite" not in str(status)
    assert "secret" not in str(status)
    assert status["error"] == "数据库不可用"


def test_vector_status_hides_error_text(monkeypatch):
    from api import services
    from db import health

    def boom() -> dict:
        return {"enabled": True, "dim": 1024, "ready": False,
                "error": "connection to server at 10.0.0.5:5432 failed: FATAL password authentication failed"}

    monkeypatch.setattr(health, "vector_status", boom)
    status = services.vector_status()
    assert status["ready"] is False
    assert "error" not in status
    assert "10.0.0.5" not in str(status)
    assert "password" not in str(status)


# ================================================================ /healthz 与文档端点

def test_healthz_stays_public_and_shallow(client):
    payload = _public(client).get("/healthz").json()
    assert payload["status"] == "ok"
    assert "://" not in str(payload)


def test_production_disables_docs_endpoints(monkeypatch):
    """生产（默认口径）关闭 /docs、/redoc、/openapi.json。"""
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("JWT_SECRET", "prod-" + "x" * 40)
    monkeypatch.setenv("ADMIN_TEACHER_IDS", "T9900002")
    from api.main import create_app

    app = create_app()
    client = TestClient(app)
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404, path


def test_development_keeps_docs(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    from api.main import create_app

    client = TestClient(create_app())
    assert client.get("/openapi.json").status_code == 200