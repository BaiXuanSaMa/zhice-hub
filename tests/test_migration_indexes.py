# -*- coding: utf-8 -*-
"""0004 索引迁移回归：索引必须真实存在，chat_messages 的索引列必须与排序口径一致。

为什么单独测：索引少了不会报错，只会让"本院学生列表"和"会话列表"在数据量上来后
变成全表扫描；而 chat_messages 的索引列写错（created_at 而非 id）会让同一毫秒内
写入的消息排序不稳定，前端分页出现重复/丢失。这两类问题都不会有异常提示。
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _config_for(db_path: Path):
    from alembic.config import Config

    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    config.set_main_option("sqlalchemy.url", "sqlite:///" + db_path.as_posix())
    return config


def _upgrade_to_head(tmp_path: Path, monkeypatch) -> Path:
    """在临时 SQLite 上跑到 head，返回库文件路径。

    注意：alembic/env.py 的 URL 解析顺序是 -x db_url > DATABASE_URL > config，
    而 tests/conftest.py 给整个会话设了 DATABASE_URL（会话级临时库）。
    所以这里必须显式把 DATABASE_URL 指向本用例的临时库，否则迁移会跑到会话库上，
    断言看起来"索引不存在"。
    """
    command = pytest.importorskip("alembic.command")

    db_path = tmp_path / "migration.db"
    url = "sqlite:///" + db_path.as_posix()
    monkeypatch.setenv("DATABASE_URL", url)
    command.upgrade(_config_for(db_path), "head")
    return db_path


def _index_names(con: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in con.execute("PRAGMA index_list(" + table + ")")}


def _index_columns(con: sqlite3.Connection, index: str) -> list[str]:
    rows = con.execute("PRAGMA index_info(" + index + ")").fetchall()
    return [row[2] for row in sorted(rows, key=lambda row: row[0])]


def test_migration_head_creates_new_indexes(tmp_path, monkeypatch):
    db_path = _upgrade_to_head(tmp_path, monkeypatch)
    con = sqlite3.connect(db_path)
    try:
        assert "ix_students_college" in _index_names(con, "students")
        assert "ix_chat_sessions_user_updated" in _index_names(con, "chat_sessions")
        assert "ix_audit_log_actor_created" in _index_names(con, "audit_log")
        # 老的 audit_log.created_at 索引保留（按时间倒序的通用查询仍在用）
        assert "ix_audit_log_created_at" in _index_names(con, "audit_log")
    finally:
        con.close()


def test_chat_messages_index_uses_id_not_created_at(tmp_path, monkeypatch):
    """取最近 N 条消息按 id 倒序，索引列必须与排序口径一致。"""
    db_path = _upgrade_to_head(tmp_path, monkeypatch)
    con = sqlite3.connect(db_path)
    try:
        assert _index_columns(con, "ix_chat_messages_session_created") == ["session_id", "id"]
    finally:
        con.close()


def test_migration_downgrade_restores_previous_shape(tmp_path, monkeypatch):
    """downgrade 必须能干净回滚：新索引消失、旧索引列还原。"""
    command = pytest.importorskip("alembic.command")

    db_path = _upgrade_to_head(tmp_path, monkeypatch)
    command.downgrade(_config_for(db_path), "0003")

    con = sqlite3.connect(db_path)
    try:
        assert "ix_students_college" not in _index_names(con, "students")
        assert "ix_chat_sessions_user_updated" not in _index_names(con, "chat_sessions")
        assert "ix_audit_log_actor_created" not in _index_names(con, "audit_log")
        assert _index_columns(con, "ix_chat_messages_session_created") == ["session_id", "created_at"]
    finally:
        con.close()

