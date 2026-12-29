# -*- coding: utf-8 -*-
"""数据库健康探针：供 FastAPI `/readyz` 使用。

覆盖契约 §10 CR-03 的向量维度校验：
- SQLite：不启用向量，跳过校验（enabled=False, ready=True）；
- Postgres：检查 pgvector 扩展 + `policy_clauses.embedding` 列的实际维度，
  与 `EMBED_DIM` 不一致时 ready=False 并给出 error（CR-03：不一致报 not ready）。

返回结构固定为 `{enabled: bool, dim: int, ready: bool, error: str|None}`，
C2 的 `/readyz` 直接把它嵌到响应的 `vector` 字段里。
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import text

from db.session import get_engine


def _parse_dim(column_type: str | None) -> int | None:
    """从 format_type 的结果（如 'vector(1024)'）解析维度。"""
    if not column_type:
        return None
    raw = str(column_type).strip()
    if "(" not in raw or ")" not in raw:
        return None
    inner = raw[raw.index("(") + 1: raw.rindex(")")].strip()
    try:
        return int(inner)
    except ValueError:
        return None


def vector_status() -> dict[str, Any]:
    """向量能力探针（契约 §10 CR-03）。不抛异常，失败以 ready=False + error 表达。"""
    from db.models import EMBED_DIM

    expected = int(EMBED_DIM)
    status: dict[str, Any] = {"enabled": False, "dim": expected, "ready": True, "error": None}

    try:
        engine = get_engine()
    except Exception as exc:  # DB 不可用时由 /readyz 的 db 探针负责，这里只报告不抛
        status.update(ready=False, error=f"数据库连接失败：{exc}")
        return status

    if engine.dialect.name != "postgresql":
        return status  # SQLite 跳过向量校验

    status["enabled"] = True
    try:
        with engine.connect() as conn:
            has_extension = conn.execute(
                text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
            ).scalar()
            if not has_extension:
                status.update(ready=False, error="pgvector 扩展未安装（CREATE EXTENSION vector）")
                return status

            column_type = conn.execute(text(
                """
                SELECT format_type(a.atttypid, a.atttypmod)
                FROM pg_attribute a
                JOIN pg_class c ON c.oid = a.attrelid
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE c.relname = 'policy_clauses'
                  AND a.attname = 'embedding'
                  AND a.attnum > 0
                  AND NOT a.attisdropped
                  AND n.nspname = ANY (current_schemas(false))
                """
            )).scalar()
            if column_type is None:
                status.update(ready=False, error="policy_clauses.embedding 列不存在（迁移未执行）")
                return status

            actual = _parse_dim(column_type)
            if actual is not None:
                status["dim"] = actual
            if actual != expected:
                status.update(
                    ready=False,
                    error=f"embedding 维度 {actual} 与 EMBED_DIM={expected} 不一致",
                )
            return status
    except Exception as exc:  # noqa: BLE001 - 探针不抛异常
        status.update(ready=False, error=f"向量维度校验失败：{exc}")
        return status


__all__ = ["vector_status"]
