# -*- coding: utf-8 -*-
"""启动种子（CR-05）：演示学生/素拓数据 + 教师账号/学生账号/管理员账号。

离线验收在全新 SQLite 上直接 `uvicorn api.main:app`，所以账号必须由应用启动时
自动 seed，且保持幂等（重复启动只更新，不重复插入）。
"""
from __future__ import annotations

import json
import logging
from typing import Any

from sqlalchemy import select

from api import config, security
from config.settings import SEEDS_DIR
from db import models as m
from db.session import session_scope

log = logging.getLogger("campus_api.seed")

_HASH_CACHE: dict[str, str] = {}


def _password_hash(password: str | None) -> str | None:
    if not password:
        return None
    if password not in _HASH_CACHE:
        _HASH_CACHE[password] = security.hash_password(password)
    return _HASH_CACHE[password]


def _load_teacher_profiles() -> list[dict]:
    """合并 guidance_projects.json（3 位教师）与 teachers.json（演示账号）。"""
    profiles: dict[str, dict] = {}
    for filename in ("guidance_projects.json", "teachers.json"):
        path = SEEDS_DIR / filename
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            log.warning("读取教师种子失败：%s", path)
            continue
        rows = data.get("teachers") if isinstance(data, dict) else None
        for row in rows or []:
            if not isinstance(row, dict):
                continue
            teacher_id = str(row.get("teacher_id") or "").strip()
            if not teacher_id:
                continue
            profile = profiles.setdefault(teacher_id, {"teacher_id": teacher_id})
            for key in ("name", "college", "unit", "role", "scope"):
                if row.get(key):
                    profile[key] = row[key]
    return list(profiles.values())


def _student_profiles() -> dict[str, dict]:
    try:
        from data.mock_edu import generator as gen

        return {str(sid): dict(profile) for sid, profile in gen.students().items()}
    except Exception:  # noqa: BLE001 - 种子缺失时不影响启动
        log.warning("读取学生演示数据失败", exc_info=True)
        return {}


def _upsert_teacher(session, profile: dict, *, role: str, scope: str) -> bool:
    teacher_id = str(profile["teacher_id"])
    row = session.get(m.Teacher, teacher_id)
    created = row is None
    if row is None:
        row = m.Teacher(teacher_id=teacher_id, name=str(profile.get("name") or teacher_id))
        session.add(row)
    row.name = str(profile.get("name") or row.name or teacher_id)
    row.college = profile.get("college") or row.college
    row.unit = profile.get("unit") or row.unit
    row.role = profile.get("role") or row.role
    row.scope = scope
    row.status = "active"
    return created


def _upsert_user(session, *, username: str, role: str, password: str | None,
                 display_name: str, college: str | None = None,
                 student_id: str | None = None, teacher_id: str | None = None) -> bool:
    row = session.execute(select(m.User).where(m.User.username == username)).scalars().first()
    created = row is None
    password_hash = _password_hash(password)
    if row is None:
        row = m.User(id=f"u-{username}", username=username, role=role)
        session.add(row)
    row.role = role
    row.display_name = display_name
    row.college = college
    row.student_id = student_id
    row.teacher_id = teacher_id
    row.status = "active"
    if password_hash:
        row.password_hash = password_hash
    return created


def _demo_usernames() -> set[str]:
    """演示账号集合（教师工号 + 演示学号），用于生产环境禁用 demo 登录。"""
    names = {str(profile["teacher_id"]) for profile in _load_teacher_profiles()}
    names.update(str(sid) for sid in _student_profiles())
    return names


def disable_demo_accounts() -> dict:
    """禁用并清空 demo 账号口令（生产 ALLOW_DEMO_LOGIN=0 时调用，幂等）。"""
    usernames = _demo_usernames()
    if not usernames:
        return {"disabled": 0, "usernames": []}
    with session_scope() as session:
        rows = session.execute(
            select(m.User).where(m.User.username.in_(usernames))
        ).scalars().all()
        for row in rows:
            row.status = "disabled"
            row.password_hash = None
        return {"disabled": len(rows), "usernames": sorted(usernames)}


def ensure_auth_seed() -> dict:
    """幂等 seed：演示账号/管理员引导账号。

    生产默认不建 demo 账号、不灌 demo 数据；只有 SEED_DEMO_DATA=1 +
    ALLOW_DEMO_LOGIN=1 才保留离线演示行为。生产管理员通过 ADMIN_BOOTSTRAP_* 或
    后续真实身份接入创建。
    """
    admin_ids = config.admin_teacher_ids()
    teacher_password = config.teacher_demo_password()
    student_password = config.student_demo_password()
    seed_demo = config.seed_demo_data()
    demo_login = config.demo_login_allowed()
    stats = {
        "teachers": 0, "users": 0, "admins": 0, "students": 0,
        "bootstrap_admin": False, "demo_data": seed_demo,
        "demo_login": demo_login, "disabled_demo_accounts": 0,
    }
    with session_scope() as session:
        if seed_demo:
            for profile in _load_teacher_profiles():
                teacher_id = str(profile["teacher_id"])
                role = "admin" if teacher_id in admin_ids else "teacher"
                scope = "全校" if role == "admin" else str(profile.get("scope") or "学院")
                if _upsert_teacher(session, profile, role=role, scope=scope):
                    stats["teachers"] += 1
                if _upsert_user(
                    session,
                    username=teacher_id,
                    role=role,
                    password=teacher_password,
                    display_name=str(profile.get("name") or teacher_id),
                    college=profile.get("college"),
                    teacher_id=teacher_id,
                ):
                    stats["users"] += 1
                if role == "admin":
                    stats["admins"] += 1

            for student_id, profile in _student_profiles().items():
                if _upsert_user(
                    session,
                    username=student_id,
                    role="student",
                    password=student_password,
                    display_name=str(profile.get("name") or student_id),
                    college=profile.get("college"),
                    student_id=student_id,
                ):
                    stats["users"] += 1
                stats["students"] += 1

        bootstrap_username = config.admin_bootstrap_username()
        bootstrap_password = config.admin_bootstrap_password()
        if bootstrap_username and bootstrap_password:
            if _upsert_user(
                session,
                username=bootstrap_username,
                role="admin",
                password=bootstrap_password,
                display_name="系统管理员",
                college=None,
            ):
                stats["users"] += 1
            stats["bootstrap_admin"] = True
    if not demo_login:
        disabled = disable_demo_accounts()
        stats["disabled_demo_accounts"] = disabled.get("disabled", 0)
    return stats


def ensure_startup_seed() -> dict:
    """应用启动时调用：建表 + 演示数据 + 账号（任何一步失败都不阻塞启动）。"""
    result: dict[str, Any] = {}
    if config.seed_demo_data():
        try:
            from data_access.bootstrap import ensure_seeded

            result["data"] = ensure_seeded()
        except Exception as exc:  # noqa: BLE001
            log.exception("演示数据初始化失败")
            result["data"] = {"error": str(exc)[:300]}
    else:
        result["data"] = {"seeded": False, "skipped": "SEED_DEMO_DATA=0"}
    try:
        result["auth"] = ensure_auth_seed()
    except Exception as exc:  # noqa: BLE001
        log.exception("账号初始化失败")
        result["auth"] = {"error": str(exc)[:300]}
    return result
