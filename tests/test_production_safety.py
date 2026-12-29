# -*- coding: utf-8 -*-
"""生产安全回归：demo 账号/演示数据/教师初审范围/会话归属/Cookie/TTL。"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy import select

from api import config
from api.errors import ApiError


def _production_env(monkeypatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("OFFLINE_MODE", "on")
    monkeypatch.delenv("ALLOW_DEMO_LOGIN", raising=False)
    monkeypatch.delenv("SEED_DEMO_DATA", raising=False)
    monkeypatch.delenv("TEACHER_DEMO_PASSWORD", raising=False)
    monkeypatch.delenv("STUDENT_DEMO_PASSWORD", raising=False)
    monkeypatch.delenv("ADMIN_TEACHER_IDS", raising=False)
    monkeypatch.delenv("ADMIN_BOOTSTRAP_USERNAME", raising=False)
    monkeypatch.delenv("ADMIN_BOOTSTRAP_PASSWORD", raising=False)
    monkeypatch.delenv("SESSION_COOKIE_SECURE", raising=False)


def test_production_disables_demo_accounts_and_data(monkeypatch):
    _production_env(monkeypatch)
    assert config.is_production() is True
    assert config.demo_login_allowed() is False
    assert config.seed_demo_data() is False
    assert config.teacher_demo_password() is None
    assert config.student_demo_password() is None
    assert config.admin_teacher_ids() == set()
    assert config.cookie_secure() is True


def test_production_seed_creates_only_bootstrap_admin(db_engine, monkeypatch):
    _production_env(monkeypatch)
    monkeypatch.setenv("ADMIN_BOOTSTRAP_USERNAME", "rootadmin")
    monkeypatch.setenv("ADMIN_BOOTSTRAP_PASSWORD", "Strong-Pass-123456")
    from api.seed import ensure_auth_seed, ensure_startup_seed
    from db import models as m
    from db.session import session_scope

    stats = ensure_auth_seed()
    assert stats["demo_data"] is False
    assert stats["demo_login"] is False
    with session_scope() as session:
        rows = session.execute(select(m.User)).scalars().all()
        by_name = {row.username: row for row in rows}
        assert "rootadmin" in by_name and by_name["rootadmin"].role == "admin"
        assert "T9900001" not in by_name
        assert "9900000001" not in by_name
        assert all(row.status == "active" for row in rows)

    result = ensure_startup_seed()
    assert result["data"].get("seeded") is False
    assert result["data"].get("skipped") == "SEED_DEMO_DATA=0"
    with session_scope() as session:
        assert session.execute(select(m.Student)).scalars().all() == []


def test_teacher_review_scope_missing_or_foreign_student(monkeypatch):
    from api.routers import teacher as teacher_router

    def _forbidden(*args, **kwargs):
        raise ApiError(403, "FORBIDDEN", "无权审核")

    monkeypatch.setattr(teacher_router, "audit_forbidden", _forbidden)
    monkeypatch.setattr(teacher_router.services, "students_in_scope",
                        lambda user: [{"student_id": "s1"}])
    request = SimpleNamespace()
    user = SimpleNamespace(user_id="u-teacher", role="teacher", college="示例学院",
                           scope="学院", display_name="教师")
    with pytest.raises(ApiError) as exc:
        teacher_router._assert_review_scope(
            request, user, [{"student_id": "s2", "活动名称": "读书笔记"}])
    assert exc.value.status_code == 403
    with pytest.raises(ApiError):
        teacher_router._assert_review_scope(request, user, [{"活动名称": "读书笔记"}])
    teacher_router._assert_review_scope(request, user, [{"student_id": "s1"}])


def test_chat_session_null_owner_rejected(monkeypatch):
    from api.routers import chat

    monkeypatch.setattr(chat.repo, "get_chat_session", lambda sid: {"id": sid, "user_id": None})
    user = SimpleNamespace(user_id="u-student", role="student")
    with pytest.raises(ApiError) as exc:
        chat._session_history(user, "legacy-null")
    assert exc.value.status_code == 403


def test_session_hours_accepts_both_env_names(monkeypatch):
    monkeypatch.delenv("SESSION_HOURS", raising=False)
    monkeypatch.setenv("CAMPUS_SESSION_TTL_HOURS", "2")
    assert config.session_hours() == 2
    monkeypatch.setenv("SESSION_HOURS", "3")
    assert config.session_hours() == 3

# ================================================================ APP_ENV 黑名单（默认生产）

@pytest.mark.parametrize("value", ["production", "prod", "staging", "prd", "PRODUCTION"])
def test_production_blacklist_treats_explicit_prod_as_production(monkeypatch, value):
    monkeypatch.setenv("APP_ENV", value)
    assert config.is_production() is True


@pytest.mark.parametrize("value", ["dev", "development", "local", "test", "testing",
                                   "DEVELOPMENT", " dev "])
def test_production_blacklist_allows_dev_environments(monkeypatch, value):
    monkeypatch.setenv("APP_ENV", value)
    assert config.is_production() is False


@pytest.mark.parametrize("unset", [True, False])
def test_unset_or_empty_app_env_means_production(monkeypatch, unset):
    """**默认即生产**：忘了设 APP_ENV 不能等于"打开 demo 账号 + 演示数据 + /docs"。"""
    if unset:
        monkeypatch.delenv("APP_ENV", raising=False)
        monkeypatch.delenv("ENVIRONMENT", raising=False)
    else:
        monkeypatch.setenv("APP_ENV", "   ")
    assert config.is_production() is True
    assert config.demo_login_allowed() is False
    assert config.seed_demo_data() is False
    assert config.admin_teacher_ids() == set()
    assert config.cookie_secure() is True
    assert config.teacher_demo_password() is None
    assert config.student_demo_password() is None


def test_unknown_env_name_falls_back_to_production(monkeypatch):
    """拼错环境名（例如 "prodution"）也必须落到生产，而不是悄悄变宽松。"""
    monkeypatch.setenv("APP_ENV", "prodution")
    assert config.is_production() is True
    assert config.demo_login_allowed() is False


# ================================================================ 占位串判定（子串匹配）

@pytest.mark.parametrize("secret", [
    "change",
    "change-me",
    "changeme",
    "your-secret",
    "your-secret-key",
    "campus-agent-dev-insecure-secret-change-me",
    "example-key-0123456789abcdefghijklmn",
    "placeholder-0123456789abcdefghijklm",
    "secret-0123456789abcdefghijklmnopqr",
    "my-password-0123456789abcdefghijklmn",
])
def test_placeholder_secrets_rejected_in_production(monkeypatch, secret):
    _production_env(monkeypatch)
    monkeypatch.setenv("ADMIN_TEACHER_IDS", "T9900002")
    monkeypatch.setenv("JWT_SECRET", secret)
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        config.validate_startup_security()


def test_placeholder_detection_is_substring_not_equality(monkeypatch):
    """原实现只比整串，占位词 + 凑长度就能过；子串匹配必须拦住。"""
    _production_env(monkeypatch)
    monkeypatch.setenv("ADMIN_TEACHER_IDS", "T9900002")
    monkeypatch.setenv("JWT_SECRET", "your-secret-key-0123456789abcdefghij")
    assert config._has_placeholder(config.explicit_jwt_secret()) is True
    with pytest.raises(RuntimeError):
        config.validate_startup_security()


def test_strong_random_secret_accepted(monkeypatch):
    _production_env(monkeypatch)
    monkeypatch.setenv("ADMIN_TEACHER_IDS", "T9900002")
    import secrets as _secrets

    monkeypatch.setenv("JWT_SECRET", _secrets.token_urlsafe(48))
    config.validate_startup_security()  # 不抛即通过


# ================================================================ 生产无管理员入口 -> 拒绝启动

def test_production_without_any_admin_entry_refuses_startup(monkeypatch):
    """能起来但谁都登不进，属于必须前置拦下的配置错误。"""
    _production_env(monkeypatch)
    monkeypatch.setenv("JWT_SECRET", "prod-" + "y" * 40)
    with pytest.raises(RuntimeError, match="管理员入口"):
        config.validate_startup_security()


def test_production_admin_teacher_ids_is_enough(monkeypatch):
    _production_env(monkeypatch)
    monkeypatch.setenv("JWT_SECRET", "prod-" + "y" * 40)
    monkeypatch.setenv("ADMIN_TEACHER_IDS", "T9900002")
    config.validate_startup_security()


def test_production_bootstrap_admin_requires_strong_password(monkeypatch):
    _production_env(monkeypatch)
    monkeypatch.setenv("JWT_SECRET", "prod-" + "y" * 40)
    monkeypatch.setenv("ADMIN_BOOTSTRAP_USERNAME", "rootadmin")

    # 太短
    monkeypatch.setenv("ADMIN_BOOTSTRAP_PASSWORD", "short")
    with pytest.raises(RuntimeError, match="ADMIN_BOOTSTRAP_PASSWORD"):
        config.validate_startup_security()

    # 够长但含占位词
    monkeypatch.setenv("ADMIN_BOOTSTRAP_PASSWORD", "change-me-please-now-1234")
    with pytest.raises(RuntimeError, match="ADMIN_BOOTSTRAP_PASSWORD"):
        config.validate_startup_security()

    # 合格
    monkeypatch.setenv("ADMIN_BOOTSTRAP_PASSWORD", "Str0ng-Radnom-Pass-2026")
    config.validate_startup_security()


def test_create_app_refuses_startup_without_admin_entry(monkeypatch):
    """生产且没有任何管理员入口 -> create_app() 直接拒绝启动。

    注意顺序：api/main.py 在模块级就执行 `app = create_app()`，
    所以必须先在**合法配置**下把模块导入进来（让模块级那次调用成功），
    再把环境改成非法状态调用 create_app()，否则异常会在 import 阶段炸掉。
    """
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("JWT_SECRET", "prod-" + "y" * 40)
    monkeypatch.setenv("ADMIN_TEACHER_IDS", "T9900002")
    from api.main import create_app  # 模块级 create_app() 在此刻用合法配置跑通

    _production_env(monkeypatch)
    monkeypatch.setenv("JWT_SECRET", "prod-" + "y" * 40)
    with pytest.raises(RuntimeError, match="管理员入口"):
        create_app()


# ================================================================ 生产忽略 SESSION_COOKIE_SECURE=0

@pytest.mark.parametrize("raw", ["0", "false", "off", "no", ""])
def test_production_ignores_cookie_secure_zero(monkeypatch, raw):
    """本地调试模板里的 SESSION_COOKIE_SECURE=0 被复制到服务器时不能关掉 Secure。"""
    _production_env(monkeypatch)
    monkeypatch.setenv("SESSION_COOKIE_SECURE", raw)
    assert config.cookie_secure() is True


def test_development_can_disable_cookie_secure(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "0")
    assert config.cookie_secure() is False


# ================================================================ 演示口令闸门（学生/教师同口径）

def test_student_demo_password_has_same_guard_as_teacher(monkeypatch):
    """修复前 student_demo_password 没有闸门：生产下 STUDENT_DEMO_PASSWORD=demo123
    会无条件生效，而教师那条路径是被拦住的——同一安全属性两种口径。"""
    _production_env(monkeypatch)
    monkeypatch.setenv("JWT_SECRET", "prod-" + "y" * 40)
    monkeypatch.setenv("ADMIN_TEACHER_IDS", "T9900002")
    monkeypatch.delenv("ALLOW_DEMO_LOGIN", raising=False)
    monkeypatch.setenv("STUDENT_DEMO_PASSWORD", "demo123")
    monkeypatch.setenv("TEACHER_DEMO_PASSWORD", "demo123")
    assert config.student_demo_password() is None
    assert config.teacher_demo_password() is None


def test_demo_password_rejected_when_weak_even_if_demo_login_allowed(monkeypatch):
    """即使显式开了演示登录，弱口令也不认（演示口令同样是登录入口）。"""
    _production_env(monkeypatch)
    monkeypatch.setenv("JWT_SECRET", "prod-" + "y" * 40)
    monkeypatch.setenv("ADMIN_TEACHER_IDS", "T9900002")
    monkeypatch.setenv("ALLOW_DEMO_LOGIN", "1")
    monkeypatch.setenv("STUDENT_DEMO_PASSWORD", "demo123")
    monkeypatch.setenv("TEACHER_DEMO_PASSWORD", "demo123")
    assert config.student_demo_password() is None
    assert config.teacher_demo_password() is None


def test_strong_demo_password_only_allowed_in_development(monkeypatch):
    _production_env(monkeypatch)
    monkeypatch.setenv("ALLOW_DEMO_LOGIN", "1")
    strong = "Demo-Only-Pass-" + "z" * 24
    monkeypatch.setenv("TEACHER_DEMO_PASSWORD", strong)
    assert config.teacher_demo_password() is None
    assert config.student_demo_password() is None
    monkeypatch.setenv("APP_ENV", "development")
    assert config.teacher_demo_password() == strong
    assert config.student_demo_password() == strong


def test_development_demo_passwords_unchanged(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.delenv("STUDENT_DEMO_PASSWORD", raising=False)
    monkeypatch.delenv("TEACHER_DEMO_PASSWORD", raising=False)
    assert config.teacher_demo_password() == "demo123"
    assert config.student_demo_password() == "demo123"