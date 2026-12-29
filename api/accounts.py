# -*- coding: utf-8 -*-
"""账号读取/认证/登录态（users + teachers 表；policy 表不在此处，CR-02）。"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select

from api import config, security
from api.errors import ApiError
from db import models as m
from db.session import session_scope


def _iso(value: Any) -> Any:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return value


def find_user(username: str) -> dict | None:
    with session_scope() as session:
        found = session.execute(select(m.User, m.TrialAccess.session_version)
            .outerjoin(m.TrialAccess).where(m.User.username == username)).first()
        if found is None:
            return None
        row, session_version = found
        return {
            "id": row.id,
            "role": row.role,
            "username": row.username,
            "password_hash": row.password_hash,
            "display_name": row.display_name or "",
            "college": row.college,
            "student_id": row.student_id,
            "teacher_id": row.teacher_id,
            "status": row.status or "active",
            "session_version": session_version,
        }


def teacher_scope(teacher_id: str | None) -> tuple[str, str | None, str | None]:
    """教师范围与学院：返回 (scope, college, display_name)。"""
    if not teacher_id:
        return "", None, None
    with session_scope() as session:
        row = session.get(m.Teacher, teacher_id)
        if row is None:
            return "", None, None
        return (row.scope or "学院"), row.college, row.name


def build_auth_user(row: dict) -> dict:
    """users 行 → AuthUser 形状（scope 按教师范围 / 学生=本人）。"""
    role = row.get("role") or "student"
    scope = "本人"
    college = row.get("college")
    display_name = row.get("display_name") or row.get("username") or ""
    if role in ("teacher", "admin"):
        teacher_scope_value, teacher_college, teacher_name = teacher_scope(row.get("teacher_id"))
        if teacher_scope_value:
            scope = teacher_scope_value
        if role == "admin":
            scope = "全校"
        if teacher_college:
            college = teacher_college
        if teacher_name:
            display_name = teacher_name
    return {
        "user_id": row["id"],
        "role": role,
        "display_name": display_name,
        "college": college,
        "scope": scope,
        "student_id": row.get("student_id"),
        "teacher_id": row.get("teacher_id"),
    }


def _role_allows(stored_role: str, requested_role: str) -> bool:
    if stored_role == "student":
        return requested_role == "student"
    if stored_role == "teacher":
        return requested_role == "teacher"
    if stored_role == "admin":
        return requested_role in ("admin", "teacher")
    return False


# 登录失败对外**只有一种文案**（不区分"账号不存在/口令错/已停用/角色不符"）。
# 原实现会对停用账号和角色不符分别回 403 + 不同文案，等于给攻击者一个枚举接口：
# 只要看到"该账号无权以所选角色登录"，就确认这个工号真实存在且角色是教师。
# 真实原因只写进 audit_log（服务端可查），不回到客户端。
LOGIN_FAILED_MESSAGE = "用户名或密码错误"
_LOGIN_FAILED_CODE = "AUTH_REQUIRED"


def authenticate(username: str, password: str, requested_role: str) -> dict:
    """校验口令并返回 AuthUser 形状。

    任何失败都抛同一个 401（见 LOGIN_FAILED_MESSAGE）。
    调用方（api/routers/auth.py）负责写审计与失败锁定，这里只做纯校验。
    """
    username = (username or "").strip()
    row = find_user(username)
    if row is None or not security.verify_password(row.get("password_hash"), password):
        raise ApiError(401, _LOGIN_FAILED_CODE, LOGIN_FAILED_MESSAGE)
    if (row.get("status") or "active") != "active":
        raise ApiError(401, _LOGIN_FAILED_CODE, LOGIN_FAILED_MESSAGE)
    if not _role_allows(row.get("role") or "", requested_role):
        raise ApiError(401, _LOGIN_FAILED_CODE, LOGIN_FAILED_MESSAGE)
    if row.get("password_hash") is None:
        raise ApiError(401, _LOGIN_FAILED_CODE, LOGIN_FAILED_MESSAGE)
    user = build_auth_user(row)
    user["session_version"] = row.get("session_version")
    return user


def failure_reason(username: str, password: str, requested_role: str) -> str:
    """登录失败的**内部**原因（只用于审计，绝不出现在响应里）。

    与 authenticate() 的判定顺序保持一致：审计里能看出到底是账号不存在、
    口令错、被停用还是角色不符，外网拿到的永远只有"用户名或密码错误"。
    """
    row = find_user((username or "").strip())
    if row is None:
        return "unknown_user"
    if not security.verify_password(row.get("password_hash"), password):
        return "bad_password"
    if (row.get("status") or "active") != "active":
        return "account_disabled"
    if not _role_allows(row.get("role") or "", requested_role):
        return "role_mismatch"
    if row.get("password_hash") is None:
        return "password_not_configured"
    return "unknown"


def claims_for(auth_user: dict) -> dict:
    return {
        "sub": auth_user["user_id"],
        "role": auth_user["role"],
        "display_name": auth_user.get("display_name") or "",
        "college": auth_user.get("college"),
        "scope": auth_user.get("scope") or "",
        "student_id": auth_user.get("student_id"),
        "teacher_id": auth_user.get("teacher_id"),
        "trial_session": auth_user.get("session_version"),
    }


def trial_session_valid(user_id: str, version: int | None) -> bool:
    with session_scope() as session:
        state = session.execute(select(m.User.status, m.TrialAccess.session_version)
            .join(m.TrialAccess).where(m.User.id == user_id)).first()
    if state is None:
        return version is None
    return state.status == "active" and state.session_version == (version if version is not None else 0)


def record_login(user_id: str) -> None:
    try:
        with session_scope() as session:
            row = session.get(m.User, user_id)
            if row is not None:
                row.last_login_at = datetime.now(timezone.utc)
    except Exception:  # noqa: BLE001 - 登录时间写失败不影响登录
        pass
