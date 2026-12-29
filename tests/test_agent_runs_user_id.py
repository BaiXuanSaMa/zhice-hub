# -*- coding: utf-8 -*-
"""C1-FIX（task-22）：agent_runs.user_id 的模型/repository 行为（契约 §1.1、CR-08）。

- 登录运行写 user_id；匿名运行写 NULL（CR-08 匿名审计）；
- recent_agent_runs（_run_dict）返回 user_id；
- 模型列 = Text NULL（对应 alembic 0003 add_column nullable=True）。
"""
from __future__ import annotations

import uuid

import sqlalchemy as sa

from data_access import repository
from db.models import AgentRun


def _payload(**overrides) -> dict:
    payload = {
        "id": uuid.uuid4().hex,
        "request_id": uuid.uuid4().hex,
        "query": "素拓分怎么计算？",
        "intent": "sutuo_calc",
        "answer": "按板块合计。",
        "latency_ms": 42,
    }
    payload.update(overrides)
    return payload


def _raw_user_id(engine, run_id: str):
    """绕过 ORM 直接读行，确认库里真实写入的是值 / NULL。"""
    with engine.connect() as conn:
        return conn.execute(
            sa.text("SELECT user_id FROM agent_runs WHERE id = :run_id"),
            {"run_id": run_id},
        ).scalar_one()


def test_agent_run_user_id_column_is_nullable_text(db_engine):
    column = AgentRun.__table__.c.user_id
    assert column.nullable is True
    assert isinstance(column.type, sa.Text)


def test_logged_in_run_writes_user_id(db_engine):
    run_id = repository.save_agent_run(_payload(user_id="T9900001"))

    assert _raw_user_id(db_engine, run_id) == "T9900001"
    row = next(r for r in repository.recent_agent_runs(limit=50) if r["id"] == run_id)
    assert row["user_id"] == "T9900001"


def test_anonymous_run_writes_null_user_id(db_engine):
    run_id = repository.save_agent_run(_payload())  # 匿名：不带 user_id

    assert _raw_user_id(db_engine, run_id) is None
    row = next(r for r in repository.recent_agent_runs(limit=50) if r["id"] == run_id)
    assert "user_id" in row
    assert row["user_id"] is None


def test_anonymous_explicit_none_user_id_writes_null(db_engine):
    run_id = repository.save_agent_run(_payload(user_id=None))

    assert _raw_user_id(db_engine, run_id) is None
