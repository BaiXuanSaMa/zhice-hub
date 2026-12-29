# -*- coding: utf-8 -*-
"""登录审计与失败锁定回归。

修复前的问题：
1. 登录失败**不写审计**——撞库、撞口令在 audit_log 里完全看不见；
2. 停用账号与角色不符分别回 403 + 不同文案，等于一个账号枚举接口；
3. 没有任何失败锁定，唯一约束是匿名聊天限流（与登录无关）。

现在的口径：
* 成功写 auth.login.ok，失败写 auth.login.fail（带内部原因码），锁定写 auth.login.locked；
* 对外只有一种失败响应（401 + 同一文案），真实原因只进审计；
* 同 (账号, IP) 5 次失败后第 6 次请求 429。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from api import rate_limit

GOOD = ("T9900002", "demo123")  # admin 种子账号（conftest 默认开发环境）


@pytest.fixture()
def client(db_engine, monkeypatch):
    """独立 SQLite + 全新 app；每个用例前清空限流桶，避免互相污染。"""
    monkeypatch.setenv("JWT_SECRET", "test-secret-w1-0123456789abcdef0123456789ab")
    monkeypatch.setenv("ADMIN_TEACHER_IDS", "T9900002")
    monkeypatch.setenv("TEACHER_DEMO_PASSWORD", "demo123")
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "0")
    from api import config

    monkeypatch.setattr(config, "cookie_secure", lambda: False)
    rate_limit.reset()
    from api.main import app
    from api.seed import ensure_startup_seed

    ensure_startup_seed()
    with TestClient(app) as test_client:
        yield test_client
    rate_limit.reset()


def _audits() -> list[dict]:
    from data_access import repository as repo

    return repo.recent_audit_log(200)


def _actions() -> list[str]:
    return [row.get("action") or "" for row in _audits()]


def _of_action(action: str) -> list[dict]:
    return [row for row in _audits() if (row.get("action") or "") == action]


def _login(client: TestClient, username: str, password: str, role: str = "teacher"):
    return client.post("/api/auth/login",
                       json={"role": role, "username": username, "password": password})


# ================================================================ 审计

def test_login_success_writes_audit(client):
    response = _login(client, *GOOD)
    assert response.status_code == 200, response.text

    rows = _of_action("auth.login.ok")
    assert rows, "登录成功必须写审计"
    row = rows[0]
    assert row["target"] == GOOD[0]
    assert row["actor_id"] == "u-" + GOOD[0]
    # IP 必须落下来（审计的可追责性依赖它）
    assert row["ip"]


def test_login_failure_writes_audit_with_reason(client):
    response = _login(client, GOOD[0], "wrong-password")
    assert response.status_code == 401

    rows = _of_action("auth.login.fail")
    assert rows, "登录失败必须写审计（修复前一条都没有）"
    detail = rows[0]["detail"]
    assert detail["ok"] is False
    assert detail["reason"] == "bad_password"
    assert rows[0]["target"] == GOOD[0]
    assert rows[0]["ip"]


@pytest.mark.parametrize("username,password,role,expected_reason", [
    ("T9900002", "bad", "teacher", "bad_password"),
    ("nobody-here", "whatever", "teacher", "unknown_user"),
    # 角色不符：账号真实存在，但对外不许暴露这一点
    ("T9900002", "demo123", "student", "role_mismatch"),
])
def test_login_failure_reason_is_internal_only(client, username, password, role,
                                               expected_reason):
    """审计里有精确原因，响应里只有统一文案。"""
    response = _login(client, username, password, role)
    assert response.status_code == 401
    body = response.json()["error"]
    assert body["code"] == "AUTH_REQUIRED"
    assert body["message"] == "用户名或密码错误"
    assert expected_reason not in response.text

    rows = _of_action("auth.login.fail")
    assert rows and rows[0]["detail"]["reason"] == expected_reason


def test_login_failures_are_indistinguishable(client):
    """口令错 / 账号不存在 / 角色不符 -> 状态码与文案逐字一致（防账号枚举）。"""
    variants = [
        ("T9900002", "bad", "teacher"),
        ("no-such-user", "bad", "teacher"),
        ("T9900002", "demo123", "student"),
    ]
    responses = [_login(client, *v) for v in variants]
    assert {r.status_code for r in responses} == {401}
    messages = {r.json()["error"]["message"] for r in responses}
    codes = {r.json()["error"]["code"] for r in responses}
    assert len(messages) == 1, messages
    assert codes == {"AUTH_REQUIRED"}


def test_disabled_account_uses_same_401(client, db_engine):
    """停用账号也回 401 同一文案（原实现是 403 "账号已停用"）。"""
    from db.session import session_scope
    from db import models as m

    with session_scope() as session:
        row = session.get(m.User, "u-T9900002")
        row.status = "disabled"

    response = _login(client, *GOOD)
    assert response.status_code == 401
    assert response.json()["error"]["message"] == "用户名或密码错误"
    rows = _of_action("auth.login.fail")
    assert rows and rows[0]["detail"]["reason"] == "account_disabled"


# ================================================================ 失败锁定

def test_six_failed_logins_returns_429(client):
    """5 次失败允许，第 6 次请求 429（任务清单硬要求）。"""
    for attempt in range(5):
        response = _login(client, GOOD[0], f"bad-{attempt}")
        assert response.status_code == 401, (attempt, response.text)

    locked = _login(client, GOOD[0], "bad-6")
    assert locked.status_code == 429
    assert locked.json()["error"]["code"] == "RATE_LIMITED"
    assert "auth.login.locked" in _actions()


def test_lockout_blocks_correct_password_too(client):
    """锁定期间即使口令正确也拒绝（否则锁定毫无意义）。"""
    for attempt in range(5):
        _login(client, GOOD[0], f"bad-{attempt}")
    blocked = _login(client, *GOOD)
    assert blocked.status_code == 429


def test_successful_login_resets_failure_counter(client):
    """成功登录清零失败窗口：否则连续正常登录几次也会被锁死。"""
    for attempt in range(4):
        assert _login(client, GOOD[0], f"bad-{attempt}").status_code == 401
    assert _login(client, *GOOD).status_code == 200

    # 计数已清零：再失败 5 次仍应是 401，第 6 次才 429
    for attempt in range(5):
        assert _login(client, GOOD[0], f"bad2-{attempt}").status_code == 401
    assert _login(client, GOOD[0], "bad2-6").status_code == 429


def test_lockout_is_per_username_and_ip(client):
    """锁定按 (账号, IP)：打满一个账号不该把别的账号一起锁死。"""
    for attempt in range(5):
        _login(client, GOOD[0], f"bad-{attempt}")
    assert _login(client, GOOD[0], "bad-6").status_code == 429
    # 换个账号（T9900001 也是种子教师）仍可正常失败/登录
    assert _login(client, "T9900001", "bad").status_code == 401


def test_login_429_does_not_leak_whether_account_exists(client):
    """不存在的账号同样会触发锁定（否则 429 与 401 的差异又能枚举账号）。"""
    for attempt in range(5):
        assert _login(client, "ghost-user", f"bad-{attempt}").status_code == 401
    assert _login(client, "ghost-user", "bad-6").status_code == 429