# -*- coding: utf-8 -*-
"""数据库引擎 / 会话管理（SQLite 本地测试、Postgres 生产共用）。

用法：
    from db.session import session_scope
    with session_scope() as s:          # 正常提交；异常自动回滚
        s.add(obj)

- 生产/测试切换：环境变量 `DATABASE_URL`（postgresql+psycopg://... 或 sqlite:///...）；
  未设置时用 `config.settings.DB_PATH`（默认 campus-agent/data/campus.db）。
- 方言自检（本轮新增）：环境变量 `DB_BACKEND`（sqlite | postgresql）。显式设置时必须与
  连接串方言一致，否则直接 RuntimeError——避免"部署写了 postgres、实际跑在 SQLite 上"
  这种静默错配；未设置时按 URL 推断，推断不出且处于生产口径时同样拒绝启动。
- 测试 fixture 可用 `configure_engine(url)` 临时换到 tmp SQLite，`reset_engine()` 还原（见 tests/conftest.py）。
- 建表：开发/测试用 Base.metadata.create_all（init_db）；生产用 Alembic（alembic upgrade head）。
"""
from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional

import sqlalchemy as sa
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

_engine: Optional[Engine] = None
_session_factory: Optional[sessionmaker] = None

# DB_BACKEND 的合法取值：与 SQLAlchemy 方言前缀一致，便于直接比较
_BACKEND_SQLITE = "sqlite"
_BACKEND_POSTGRES = "postgresql"
DB_BACKENDS = (_BACKEND_SQLITE, _BACKEND_POSTGRES)

# 视为"开发/测试"的 APP_ENV 取值；其余（含未设置）按生产口径强校验。
# 本模块刻意不 import api.config：db 层只读环境变量，既避开循环依赖，
# 也避免"环境判定"出现两份实现被改歪。
_DEV_ENVS = {"dev", "development", "local", "test", "testing"}


def app_env() -> str:
    """部署环境标识（与 api.config.app_env 同口径：APP_ENV > ENVIRONMENT）。"""
    return (os.getenv("APP_ENV") or os.getenv("ENVIRONMENT") or "").strip().lower()


def is_production() -> bool:
    """黑名单判定：不像开发/测试的，一律按生产处理（fail-closed）。"""
    return app_env() not in _DEV_ENVS


def db_backend(value: str | None = None) -> str:
    """解析 DB_BACKEND：显式值优先，未设置返回空串表示"按 URL 推断"。"""
    raw = (value if value is not None else os.getenv("DB_BACKEND") or "").strip().lower()
    if not raw:
        return ""
    if raw not in DB_BACKENDS:
        raise RuntimeError(
            "DB_BACKEND=" + repr(raw) + " 非法，只能是 " + " / ".join(DB_BACKENDS)
        )
    return raw


def backend_of_url(url: str) -> str:
    """从连接串推断方言（只区分 sqlite / postgresql，其它返回空串）。"""
    lowered = str(url or "").strip().lower()
    if lowered.startswith(_BACKEND_SQLITE):
        return _BACKEND_SQLITE
    if lowered.startswith(_BACKEND_POSTGRES) or lowered.startswith("postgres"):
        return _BACKEND_POSTGRES
    return ""


def _mask_url(url: str) -> str:
    """脱敏展示连接串：只保留方言与库名，绝不把口令写进异常信息。"""
    text = str(url or "")
    if "@" in text:  # postgresql+psycopg://user:pass@host/db
        head, _, tail = text.partition("@")
        return head.split("://")[0] + "://***@" + tail
    return text


def assert_backend(url: str) -> str:
    """断言"配置声明的后端"与"连接串真实方言"一致，返回最终后端名。

    - 显式 DB_BACKEND 与 URL 不一致 -> RuntimeError（配错就是配错，开发环境也不放过）；
    - 未设置 -> 按 URL 推断；
    - 生产口径下推断不出方言 -> RuntimeError（不允许"跑在哪个库上不知道"）。
    """
    inferred = backend_of_url(url)
    declared = db_backend()
    if declared and inferred and declared != inferred:
        raise RuntimeError(
            "DB_BACKEND=" + declared + " 与 DATABASE_URL 方言（" + inferred
            + "）不一致：" + _mask_url(url)
        )
    resolved = declared or inferred
    if not resolved and is_production():
        raise RuntimeError(
            "无法判定数据库后端：请显式设置 DB_BACKEND=sqlite|postgresql（当前 URL："
            + _mask_url(url) + "）"
        )
    return resolved


def database_url() -> str:
    """解析数据库连接串：DATABASE_URL > config.settings.DB_PATH（SQLite 默认）。

    解析完成后立即做 DB_BACKEND 一致性断言，环境变量配错时在这里就拒绝，
    而不是等到查询阶段才出现"表不存在"之类的误导性报错。
    """
    explicit = (os.getenv("DATABASE_URL") or "").strip()
    if explicit:
        # 允许 postgresql://（psycopg3 驱动）这种简写
        if explicit.startswith("postgresql://"):
            explicit = "postgresql+psycopg://" + explicit[len("postgresql://"):]
        assert_backend(explicit)
        return explicit

    from config.settings import DB_PATH

    db_path = Path(DB_PATH)
    resolved = "sqlite:///" + db_path.expanduser().as_posix()
    assert_backend(resolved)
    return resolved


def _sqlite_on_connect(dbapi_conn, _record) -> None:  # noqa: ANN001 - SQLAlchemy 回调签名
    """SQLite 并发/一致性设置（与旧 data_access/db.py 的 PRAGMA 保持一致）。"""
    cursor = dbapi_conn.cursor()
    cursor.execute("PRAGMA foreign_keys = ON")
    cursor.execute("PRAGMA journal_mode = WAL")
    cursor.execute("PRAGMA synchronous = NORMAL")
    cursor.execute("PRAGMA busy_timeout = 5000")
    cursor.close()


def create_db_engine(url: str | None = None) -> Engine:
    """按连接串创建 Engine（SQLite 自动建目录、加 PRAGMA；Postgres 开 pool_pre_ping）。"""
    resolved = url or database_url()
    kwargs: dict = {"future": True}
    if resolved.startswith("sqlite"):
        if resolved.startswith("sqlite:///") and not resolved.endswith(":memory:"):
            raw_path = resolved[len("sqlite:///"):]
            path = Path(raw_path)
            if raw_path and not raw_path.startswith("file:"):
                path.parent.mkdir(parents=True, exist_ok=True)
        kwargs["connect_args"] = {"timeout": 5.0, "check_same_thread": False}
        engine = create_engine(resolved, **kwargs)
        event.listen(engine, "connect", _sqlite_on_connect)
        return engine
    kwargs["pool_pre_ping"] = True
    return create_engine(resolved, **kwargs)


def get_engine() -> Engine:
    """全局 Engine（首次调用时按 database_url() 创建）。"""
    global _engine
    if _engine is None:
        _engine = create_db_engine()
    return _engine


def get_session_factory() -> sessionmaker:
    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(bind=get_engine(), expire_on_commit=False)
    return _session_factory


def configure_engine(url: str | None = None) -> Engine:
    """显式重建全局 Engine（测试 fixture / 多库切换用）。返回新 Engine。"""
    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _session_factory = None
    _engine = create_db_engine(url)
    return _engine


def reset_engine() -> None:
    """清理全局 Engine，下次访问时回到 database_url() 默认值。"""
    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _session_factory = None


@contextmanager
def session_scope() -> Iterator[Session]:
    """事务边界：正常路径 commit，异常 rollback，最后 close。"""
    db_session = get_session_factory()()
    try:
        yield db_session
        db_session.commit()
    except Exception:
        db_session.rollback()
        raise
    finally:
        db_session.close()


def init_db() -> None:
    """幂等建表（开发/测试/离线演示用；生产用 alembic upgrade head）。"""
    from db.models import Base  # 延迟导入，避免 db.session <-> db.models 循环

    Base.metadata.create_all(get_engine())
