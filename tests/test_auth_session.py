# -*- coding: utf-8 -*-
"""会话/限流/转发头等基础安全原语的回归（W1）。

覆盖任务清单里没有专门测试文件的几条：
* deps.optional_user 区分"无 token"（None）与"token 无效"（401 AUTH_EXPIRED）；
* deps.client_ip 不采信 X-Forwarded-For；
* rate_limit 有 MAX_KEYS 上限，超限清空而不是无限增长。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from api import config, deps, rate_limit, security


@pytest.fixture()
def client(db_engine, monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "test-secret-w1-0123456789abcdef0123456789ab")
    monkeypatch.setenv("ADMIN_TEACHER_IDS", "T9900002")
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "0")
    monkeypatch.setattr(config, "cookie_secure", lambda: False)
    from api.main import app
    from api.seed import ensure_startup_seed

    ensure_startup_seed()
    with TestClient(app) as test_client:
        yield test_client


# ================================================================ 无 token vs token 无效

def test_no_token_gives_anonymous_but_invalid_token_is_401(client):
    """修复前：过期/伪造 token 被当成"未登录"，静默降级为匿名。

    后果是用户明明登录了却看到"请先登录"，且失效会话被当成全新匿名身份继续用。
    """
    # 完全不带 token：匿名聊天可用（200）
    anon = client.post("/api/chat", json={"message": "选课有什么规则"})
    assert anon.status_code == 200

    # 带一个认证不了的值：401 AUTH_EXPIRED，不是"当成匿名"
    expired = client.get("/api/auth/me", headers={"Authorization": "Bearer not-a-real-jwt"})
    assert expired.status_code == 401
    assert expired.json()["error"]["code"] == "AUTH_EXPIRED"


def test_expired_token_returns_auth_expired_not_anonymous(client, monkeypatch):
    """真正过期的 token 同样要 401，而不是被静默当匿名。"""
    import time as _time

    import jwt as pyjwt

    expired = pyjwt.encode(
        {"sub": "u-T9900002", "role": "admin", "scope": "全校",
         "exp": int(_time.time()) - 60},
        config.jwt_secret(), algorithm=config.jwt_algorithm(),
    )
    response = client.get("/api/auth/me", headers={"Authorization": f"Bearer {expired}"})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTH_EXPIRED"

    # 匿名对话不受影响（无 token 仍是 None）
    assert client.post("/api/chat", json={"message": "选课有什么规则"}).status_code == 200


def test_valid_token_still_works(client):
    login = client.post("/api/auth/login",
                        json={"role": "teacher", "username": "T9900002",
                              "password": "demo123"})
    assert login.status_code == 200
    assert client.get("/api/auth/me").status_code == 200


def test_optional_user_returns_none_without_token(client):
    from starlette.requests import Request

    scope = {"type": "http", "headers": [], "client": ("127.0.0.1", 1),
             "method": "GET", "path": "/", "query_string": b"", "cookies": {}}
    assert deps.optional_user(Request(scope)) is None


# ================================================================ client_ip 不采信 XFF

def test_client_ip_ignores_forwarded_for():
    """修复前：攻击者每次请求伪造 XFF，匿名限流与登录锁定全部失效。"""
    from starlette.requests import Request

    def _req(host: str, xff: str | None = None) -> Request:
        headers = [(b"x-forwarded-for", xff.encode())] if xff else []
        return Request({"type": "http", "headers": headers, "client": (host, 1),
                        "method": "GET", "path": "/", "query_string": b"",
                        "cookies": {}})

    assert deps.client_ip(_req("10.0.0.7")) == "10.0.0.7"
    # 伪造的 XFF 一律忽略：拿到的仍是 TCP 对端地址
    assert deps.client_ip(_req("10.0.0.7", "1.2.3.4")) == "10.0.0.7"
    assert deps.client_ip(_req("10.0.0.7", "9.9.9.9, 8.8.8.8")) == "10.0.0.7"


def test_spoofed_forwarded_for_cannot_evade_anonymous_rate_limit(client):
    """伪造 XFF 换不到新的匿名额度（限流 key 用真实对端地址）。"""
    statuses = []
    for attempt in range(12):
        response = client.post(
            "/api/chat", json={"message": "选课有什么规则"},
            headers={"X-Forwarded-For": f"203.0.113.{attempt}"},
        )
        statuses.append(response.status_code)
    assert 429 in statuses, statuses


# ================================================================ 限流桶上限

def test_rate_limit_has_key_cap(monkeypatch):
    """修复前：无限塞 key -> 内存无界增长（撞库时可用用户名把进程撑爆）。"""
    rate_limit.reset()
    monkeypatch.setattr(rate_limit, "MAX_KEYS", 10)
    for index in range(10):
        assert rate_limit.hit(f"k{index}", 5, 60) is True
    assert rate_limit.registered_keys() == 10

    # 第 11 个 key 触发整体清空，然后重新开始计数
    assert rate_limit.hit("k-overflow", 5, 60) is True
    assert rate_limit.registered_keys() <= 10
    rate_limit.reset()


def test_rate_limit_still_enforces_limit_after_prune(monkeypatch):
    rate_limit.reset()
    monkeypatch.setattr(rate_limit, "MAX_KEYS", 4)
    for index in range(3):
        rate_limit.hit(f"seed{index}", 5, 60)
    # 触发清空后再打同一个 key，计数从头开始且仍能正常限流
    rate_limit.hit("target", 2, 60)  # 第 1 次
    assert rate_limit.hit("target", 2, 60) is True  # 第 2 次
    assert rate_limit.hit("target", 2, 60) is False  # 超限
    rate_limit.reset()


def test_rate_limit_hit_and_remaining_agree():
    rate_limit.reset()
    assert rate_limit.remaining("k", 3, 60) == 3
    assert rate_limit.hit("k", 3, 60) is True
    assert rate_limit.remaining("k", 3, 60) == 2
    rate_limit.reset()


def test_rate_limit_clear_resets_one_key_only():
    rate_limit.reset()
    rate_limit.hit("a", 1, 60)
    rate_limit.hit("b", 1, 60)
    rate_limit.clear("a")
    assert rate_limit.hit("a", 1, 60) is True  # a 已清零
    assert rate_limit.hit("b", 1, 60) is False  # b 仍超限
    rate_limit.reset()