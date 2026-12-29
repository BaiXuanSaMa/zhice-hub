# -*- coding: utf-8 -*-
"""pytest 公共配置：强制离线模式 + 独立的临时数据库（绝不碰 data/campus.db）。

修复记录（2026-12-21）：
    原实现只设了 OFFLINE_MODE=on，没设 DATABASE_URL/DB_PATH，于是
    tests/test_agent.py 的 autouse `ensure_seeded()` 会直接写**本机真实演示库**
    data/campus.db（实测已有 tool_audit 3958 行）。后果：
      1. 答辩前跑一次测试就污染演示数据；
      2. 本机库的脏状态让测试结果不可复现（CI 干净、本地红）。

现在的口径：
    * 会话启动时把 DATABASE_URL 指向一个 **会话级临时目录** 下的 SQLite；
    * 断言它绝不指向 <repo>/data，指错就立刻 pytest.exit；
    * db_engine / db_session / seeded_db fixture 继续在 tmp_path 上另建独立库。
"""
import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ["OFFLINE_MODE"] = "on"

# 生产判定已改为黑名单（APP_ENV 不在 dev/development/local/test/testing 即按生产）：
# 测试套件大量依赖 demo 账号与演示种子，因此这里必须显式声明自己在「开发环境」。
# 注意用 setdefault：test_production_safety.py 会 monkeypatch.setenv("APP_ENV","production")，
# 不受本行影响（monkeypatch 在用例内覆盖，且用例结束自动还原）。
os.environ.setdefault("APP_ENV", "development")

# ---------------------------------------------------------------- 测试库隔离
# 会话级临时目录：整个 pytest 进程共用一个。
# 注意：不能直接 mkdtemp() —— 本环境 TEMP/TMP 可能未设置，tempfile 会回落到当前
# 工作目录（仓库根）留下一堆 campus-pytest-* 脏目录。这里显式放到 .tmp/（已 gitignore）。
_TMP_ROOT = ROOT / ".tmp"
_TMP_ROOT.mkdir(parents=True, exist_ok=True)
_SESSION_DB_DIR = Path(tempfile.mkdtemp(prefix="pytest-session-", dir=_TMP_ROOT))
_SESSION_DB = _SESSION_DB_DIR / "session.db"
os.environ["DATABASE_URL"] = "sqlite:///" + _SESSION_DB.as_posix()
# 清掉可能从 .env 带进来的 DB_PATH，避免 config.settings 覆盖 DATABASE_URL 之外的路径
os.environ.setdefault("DB_BACKEND", "sqlite")


def pytest_configure(config):  # noqa: ANN001 - pytest hook
    """兜底断言：测试期间的数据源绝不能落在仓库 data/ 目录。"""
    from db.session import database_url

    resolved = database_url()
    data_dir = (ROOT / "data").as_posix()
    if data_dir in resolved.replace("\\", "/"):
        pytest.exit(
            "测试库指向仓库 data/ 目录，已中止（会污染演示数据）：" + resolved,
            returncode=2,
        )


@pytest.fixture()
def db_engine(tmp_path):
    """临时 SQLite 引擎 + 全量建表（含 v2 新表）；结束后还原全局 Engine。"""
    from db import session as db_session
    from db.models import Base

    url = "sqlite:///" + (tmp_path / "test.db").as_posix()
    engine = db_session.configure_engine(url)
    Base.metadata.create_all(engine)
    try:
        yield engine
    finally:
        db_session.reset_engine()


@pytest.fixture()
def db_session(db_engine):
    """绑定临时库的事务会话（正常提交；测试内可自行 rollback）。"""
    from db.session import session_scope

    with session_scope() as session:
        yield session


@pytest.fixture()
def seeded_db(db_engine):
    """临时库上灌入演示种子（学生/课程/素拓），供 v2 集成测试使用。"""
    from data_access.bootstrap import ensure_seeded

    ensure_seeded()
    return db_engine
