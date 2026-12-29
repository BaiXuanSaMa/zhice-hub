# -*- coding: utf-8 -*-
"""运维脚本 scripts/create_user.py 与数据层护栏（DB_BACKEND / sqlite shim）的回归。

这里的每个断言都对应一条"配错也不报错、但结果全错"的风险：
  * DB_BACKEND 与 DATABASE_URL 不一致 -> 部署写着 Postgres、实际跑在 SQLite；
  * sqlite3 兼容层在 Postgres 下被调用 -> 连到空的本地库，数据"凭空消失"；
  * create_user 不幂等 / 不写审计 -> 运维重复执行就多出一个账号，出事无法追溯。
"""
from __future__ import annotations

import pytest
from sqlalchemy import select

from db import session as db_session


# ---------------------------------------------------------------- DB_BACKEND 护栏

def test_db_backend_mismatch_raises(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@localhost:5432/campus")
    monkeypatch.setenv("DB_BACKEND", "sqlite")
    with pytest.raises(RuntimeError) as exc:
        db_session.database_url()
    assert "DB_BACKEND" in str(exc.value)


def test_db_backend_illegal_value_raises(monkeypatch):
    monkeypatch.setenv("DB_BACKEND", "mysql")
    with pytest.raises(RuntimeError):
        db_session.db_backend()


def test_db_backend_matches_url(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + (tmp_path / "x.db").as_posix())
    monkeypatch.setenv("DB_BACKEND", "sqlite")
    assert db_session.database_url().startswith("sqlite:///")
    assert db_session.assert_backend("sqlite:///x.db") == "sqlite"


def test_postgres_url_is_normalised(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@localhost:5432/campus")
    monkeypatch.setenv("DB_BACKEND", "postgresql")
    assert db_session.database_url().startswith("postgresql+psycopg://")


def test_backend_inferred_when_env_missing(monkeypatch):
    monkeypatch.delenv("DB_BACKEND", raising=False)
    assert db_session.assert_backend("sqlite:///x.db") == "sqlite"
    assert db_session.backend_of_url("postgresql+psycopg://u:p@h/db") == "postgresql"


def test_production_requires_resolvable_backend(monkeypatch):
    """生产口径下"看不出后端"要拒绝启动，而不是猜。"""
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("DB_BACKEND", raising=False)
    with pytest.raises(RuntimeError):
        db_session.assert_backend("mysql://u:p@h/db")


def test_error_message_masks_credentials(monkeypatch):
    monkeypatch.setenv("DB_BACKEND", "sqlite")
    with pytest.raises(RuntimeError) as exc:
        db_session.assert_backend("postgresql+psycopg://user:secret-pw@db:5432/campus")
    assert "secret-pw" not in str(exc.value)


def test_sqlite_shim_refuses_postgres(monkeypatch):
    from data_access import db as shim

    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@localhost:5432/campus")
    for func, args in (
        (shim.get_conn, ()),
        (shim.query_all, ("SELECT 1",)),
        (shim.query_one, ("SELECT 1",)),
        (shim.execute, ("SELECT 1",)),
        (shim.init_db, ()),
    ):
        with pytest.raises(RuntimeError) as exc:
            func(*args)
        assert "legacy sqlite shim used under Postgres" in str(exc.value)


# ---------------------------------------------------------------- create_user 脚本

def _run(monkeypatch, *argv):
    from scripts import create_user

    return create_user.main(list(argv))


def test_create_user_student(db_engine, monkeypatch):
    from api import security
    from db import models as m
    from db.session import session_scope

    assert _run(monkeypatch, "--username", "s9001", "--role", "student",
                "--student-id", "s9001", "--name", "测试学生",
                "--password", "Strong-Pass-2026") == 0

    with session_scope() as session:
        row = session.execute(
            select(m.User).where(m.User.username == "s9001")
        ).scalars().one()
        assert row.role == "student"
        assert row.student_id == "s9001"
        assert row.display_name == "测试学生"
        assert security.verify_password(row.password_hash, "Strong-Pass-2026")
        assert not security.verify_password(row.password_hash, "wrong")


def test_create_user_teacher_writes_teacher_profile(db_engine, monkeypatch):
    from db import models as m
    from db.session import session_scope

    _run(monkeypatch, "--username", "T9001", "--role", "teacher",
         "--teacher-id", "T9001", "--name", "王老师",
         "--college", "示例学院", "--scope", "学院",
         "--password", "Strong-Pass-2026")

    with session_scope() as session:
        teacher = session.get(m.Teacher, "T9001")
        assert teacher is not None
        assert teacher.college == "示例学院"
        assert teacher.scope == "学院"
        assert teacher.user_id == "u-T9001"


def test_create_user_admin_requires_university_scope(db_engine, monkeypatch):
    """admin 可以不给 scope（默认全校），但显式给成「学院」必须被拒绝。"""
    with pytest.raises(SystemExit):
        _run(monkeypatch, "--username", "root1", "--role", "admin",
             "--name", "系统管理员", "--scope", "学院",
             "--password", "Strong-Pass-2026")

    assert _run(monkeypatch, "--username", "root1", "--role", "admin",
                "--name", "系统管理员",
                "--scope", "全校", "--password", "Strong-Pass-2026") == 0


def test_create_user_admin_without_teacher_id_is_allowed(db_engine, monkeypatch):
    """管理员不要求 --teacher-id（部署文档即按此写法）。

    历史缺陷：脚本的用法示例写的是"不传 --teacher-id"，但校验强制要求，
    照文档操作会直接 exit 1，导致运维建不出第一个可登录账号。
    登录后 admin 的 scope 由 api/accounts.build_auth_user 恒定为「全校」，
    并不依赖 teachers 表，所以这里不该强制工号。
    """
    assert _run(monkeypatch, "--username", "root_admin", "--role", "admin",
                "--name", "系统管理员", "--scope", "全校",
                "--password", "Strong-Pass-2026") == 0

    from api import accounts
    user = accounts.authenticate("root_admin", "Strong-Pass-2026", "admin")
    assert user["role"] == "admin"
    assert user["scope"] == "全校"
    assert user["teacher_id"] is None


def test_create_user_is_idempotent(db_engine, monkeypatch):
    from db import models as m
    from db.session import session_scope

    for _ in range(2):
        _run(monkeypatch, "--username", "s9002", "--role", "student",
             "--student-id", "s9002", "--name", "学生二",
             "--password", "Strong-Pass-2026")

    with session_scope() as session:
        rows = session.execute(
            select(m.User).where(m.User.username == "s9002")
        ).scalars().all()
        assert len(rows) == 1, "重复执行不应产生第二个账号"


def test_create_user_writes_audit(db_engine, monkeypatch):
    from data_access import repository as repo

    _run(monkeypatch, "--username", "s9003", "--role", "student",
         "--student-id", "s9003", "--password", "Strong-Pass-2026")
    entries = [item for item in repo.recent_audit_log(50)
               if item.get("action") == "admin.user.create"]
    assert entries
    assert entries[0]["target"] == "s9003"
    detail = entries[0]["detail"] or {}
    assert detail.get("role") == "student"


def test_create_user_new_account_requires_password(db_engine, monkeypatch):
    with pytest.raises(SystemExit):
        _run(monkeypatch, "--username", "s9004", "--role", "student",
             "--student-id", "s9004")


def test_create_user_student_requires_student_id(db_engine, monkeypatch):
    with pytest.raises(SystemExit):
        _run(monkeypatch, "--username", "s9005", "--role", "student",
             "--password", "Strong-Pass-2026")

