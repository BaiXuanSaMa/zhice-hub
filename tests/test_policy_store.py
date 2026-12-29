# -*- coding: utf-8 -*-
"""policy 版本库测试：draft / publish / rollback / ingest / diff / 审计 / 索引失效。

依赖 SQLAlchemy（C1 的 db/models.py + db/session.py）；用 conftest 的 db_engine
fixture 在 tmp_path 建独立 SQLite 库，绝不碰 data/campus.db。
SQLAlchemy 尚未安装时整文件 skip（安装后自动生效）。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

pytest.importorskip("sqlalchemy")

from sqlalchemy import func, select  # noqa: E402

from db.models import AuditLog, PolicyIngestJob  # noqa: E402
from db.session import session_scope  # noqa: E402
from policy.compiler import compile_markdown  # noqa: E402
from policy.ingest import ingest_upload  # noqa: E402
from policy.models import CompiledDocument, PolicyDocumentMeta, PolicyParseError, PolicyTable  # noqa: E402
from policy.store import (  # noqa: E402
    PolicyDocExistsError,
    PolicyNotFoundError,
    PolicyStore,
    PolicyStoreError,
    PolicyVersionExistsError,
)
import policy.retrieval as retrieval  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CN_NUMBERS = "一二三四五六七八九十"


def _meta(**over) -> dict:
    meta = {
        "pack": "sutuo",
        "title": "测试办法（2026 年修订）",
        "doc_no": "示例〔2026〕99号",
        "issuer": "测试学院",
        "effective_date": "2026-01-01",
        "doc_key": "test_policy",
        "version_label": "2026.1",
        "role": "policy",
    }
    meta.update(over)
    return meta


def _markdown(texts: list[str] | None = None) -> str:
    texts = list(texts) if texts is not None else ["甲规定。", "乙规定。", "丙规定。"]
    parts: list[str] = ["# 测试办法（2026 年修订）\n"]
    for index, text in enumerate(texts):
        number = CN_NUMBERS[index] if index < len(CN_NUMBERS) else str(index + 1)
        parts.append("\n## 第" + number + "条\n\n- " + text + "\n")
    return "".join(parts)


def _compiled(texts: list[str] | None = None, meta: dict | None = None) -> CompiledDocument:
    return compile_markdown(_markdown(texts), meta or _meta())


@pytest.fixture()
def store(db_engine) -> PolicyStore:
    return PolicyStore()


def _audit_count(action: str) -> int:
    with session_scope() as session:
        return session.scalar(
            select(func.count()).select_from(AuditLog).where(AuditLog.action == action)
        ) or 0


# ---------------- draft ----------------

def test_create_draft_and_get_version(store):
    compiled = _compiled()
    version_id = store.create_draft(PolicyDocumentMeta.from_dict(_meta()), compiled, created_by="tester")
    assert version_id > 0

    version = store.get_version(version_id)
    assert version["status"] == "draft"
    assert version["document_id"] > 0
    assert version["meta"]["doc_no"] == "示例〔2026〕99号"
    assert version["meta"]["role"] == "policy"
    assert version["clause_count"] == len(compiled.clauses)
    assert version["table_count"] == 0
    assert isinstance(version["warnings"], list)
    assert version["document"]["pack"] == "sutuo"
    assert [row["clause_key"] for row in store.clauses(version_id)] == compiled.clause_keys()


def test_create_draft_stores_tables(store):
    compiled = _compiled()
    compiled.tables = [PolicyTable(
        table_id="sutuo:test:t1", caption="表 1 分值", headers=["级别", "分值"],
        rows=[["国家级", "7"], ["省级", "5"]],
    )]
    version_id = store.create_draft(_meta(), compiled, created_by="tester")
    version = store.get_version(version_id)
    assert version["table_count"] == 1
    tables = store.tables(version_id)
    assert tables[0]["headers"] == ["级别", "分值"]
    assert tables[0]["rows"][0] == ["国家级", "7"]


def test_create_draft_rejects_empty_clauses(store):
    meta = PolicyDocumentMeta.from_dict(_meta())
    with pytest.raises(PolicyStoreError):
        store.create_draft(meta, CompiledDocument(meta=meta), created_by="tester")


def test_list_documents_and_versions(store):
    first = store.create_draft(_meta(), _compiled(), created_by="tester")
    second = store.create_draft(_meta(version_label="2026.2"), _compiled(["新甲。", "乙规定。", "丙规定。"]),
                                created_by="tester")
    documents = store.list_documents()
    assert len(documents) == 1
    document = documents[0]
    assert document["pack"] == "sutuo"
    assert document["version_count"] == 2
    versions = store.list_versions(document["id"])
    assert {row["id"] for row in versions} == {first, second}
    assert store.get_version(999999) is None


# ---------------- publish ----------------

def test_publish_success_and_archive(store):
    before_index = retrieval.index_version()
    version_id = store.create_draft(_meta(), _compiled(), created_by="tester")
    result = store.publish(version_id, actor="admin")
    assert result["ok"] and not result["already_published"]
    assert result["current_version_id"] == version_id
    assert result["index_version"] == before_index + 1
    assert result["affected_packs"] == ["sutuo"]
    document_id = result["document_id"]
    assert store.get_version(version_id)["status"] == "published"
    assert store.current_version(document_id)["id"] == version_id
    assert _audit_count("policy.publish") == 1

    published_at = store.get_version(version_id)["published_at"]
    assert published_at and published_at.endswith("Z")


def test_publish_archives_previous_and_rollback(store):
    first = store.create_draft(_meta(), _compiled(), created_by="tester")
    store.publish(first, actor="admin")
    second = store.create_draft(
        _meta(version_label="2026.2"),
        _compiled(["甲规定（修订）。", "乙规定。", "丙规定。"]),
        created_by="tester",
    )
    result = store.publish(second, actor="admin")
    document_id = result["document_id"]
    assert result["archived_version_ids"] == [first]
    assert store.get_version(first)["status"] == "archived"

    rollback = store.rollback(first, actor="admin")
    assert rollback["ok"] and not rollback["already_current"]
    assert rollback["current_version_id"] == first
    assert store.get_version(second)["status"] == "archived"
    assert store.get_version(first)["status"] == "published"
    assert store.current_version(document_id)["version_label"] == "2026.1"
    relations = store.get_version(first)["relations"]
    assert any(relation["relation_type"] == "rollback" for relation in relations)
    assert _audit_count("policy.rollback") == 1


def test_publish_idempotent_and_archived_rejected(store):
    first = store.create_draft(_meta(), _compiled(), created_by="tester")
    payload = store.publish(first, actor="admin")
    again = store.publish(first, actor="admin")
    assert again["ok"] and again["already_published"]
    assert payload["current_version_id"] == again["current_version_id"]
    second = store.create_draft(_meta(version_label="2026.2"), _compiled(["新甲。"]), created_by="tester")
    store.publish(second, actor="admin")
    archived = store.publish(first, actor="admin")
    assert archived["ok"] is False
    assert archived["error"] == "VALIDATION_ERROR"


def test_publish_gate_blocks_missing_meta(store):
    meta = _meta(doc_no="", effective_date=None)
    version_id = store.create_draft(meta, _compiled(meta=meta), created_by="tester")
    result = store.publish(version_id, actor="admin")
    assert result["ok"] is False
    assert result["error"] == "POLICY_PARSE_ERROR"
    assert any("missing_doc_no" in problem for problem in result["problems"])
    assert any("missing_effective_date" in problem for problem in result["problems"])
    assert store.get_version(version_id)["status"] == "draft"


def test_rollback_requires_published_target(store):
    version_id = store.create_draft(_meta(), _compiled(), created_by="tester")
    result = store.rollback(version_id, actor="admin")
    assert result["ok"] is False
    assert result["error"] == "VALIDATION_ERROR"


def test_rollback_document_checks_ownership(store):
    version_id = store.create_draft(_meta(), _compiled(), created_by="tester")
    store.publish(version_id, actor="admin")
    other = store.create_draft(
        _meta(doc_no="示例〔2026〕98号", title="另一份办法", doc_key="other", version_label="2026.1"),
        _compiled(meta=_meta(doc_no="示例〔2026〕98号", title="另一份办法", doc_key="other", version_label="2026.1")),
        created_by="tester",
    )
    other_document = store.get_version(other)["document_id"]
    with pytest.raises(PolicyNotFoundError):
        store.rollback_document(other_document, version_id, actor="admin")


def test_rule_json_not_modified_by_publish(store):
    rules_file = ROOT / "config" / "rules" / "sutuo_rules.json"
    if not rules_file.is_file():
        pytest.skip("规则 JSON 尚未交付")
    before = hashlib.sha256(rules_file.read_bytes()).hexdigest()
    version_id = store.create_draft(_meta(), _compiled(), created_by="tester")
    result = store.publish(version_id, actor="admin")
    after = hashlib.sha256(rules_file.read_bytes()).hexdigest()
    assert before == after
    assert result["rule_hints"][0]["file"].endswith("sutuo_rules.json")
    assert "不自动修改" in result["rule_hints"][0]["note"]


# ---------------- ingest ----------------

def _ingest(store, texts, meta=None, **kwargs):
    meta = dict(meta or _meta())
    return ingest_upload(store, "测试办法.md", _markdown(texts).encode("utf-8"), meta, **kwargs)


def test_ingest_first_version_then_update(store):
    first = _ingest(store, None, created_by="tester")
    assert first["created_document"] is True
    assert first["status"] == "draft"
    diff = first["diff"]
    assert diff["added"]
    assert not diff["changed"]
    assert diff["affected_packs"] == ["sutuo"]
    assert isinstance(first["warnings"], list)

    document_id = first["document_id"]
    second = _ingest(
        store,
        ["甲规定（修订）。", "乙规定。", "丙规定。"],
        _meta(version_label="2026.2", document_id=document_id),
        created_by="tester",
    )
    assert second["document_id"] == document_id
    assert second["created_document"] is False
    assert second["diff"]["changed"]
    assert second["diff"]["summary"]["changed"] >= 1
    assert len(store.list_versions(document_id)) == 2


def test_ingest_doc_exists_conflict(store):
    _ingest(store, None, created_by="tester")
    with pytest.raises(PolicyDocExistsError) as exc:
        _ingest(store, None, created_by="tester")
    assert exc.value.code == "POLICY_DOC_EXISTS"
    assert exc.value.http_status == 409
    with session_scope() as session:
        failed = session.scalar(
            select(func.count()).select_from(PolicyIngestJob).where(PolicyIngestJob.status == "failed")
        ) or 0
    assert failed >= 1


def test_ingest_create_new_without_doc_no(store):
    meta = _meta(doc_no="", title="无文号内部指引", doc_key="internal")
    first = _ingest(store, None, meta, created_by="tester")
    with pytest.raises(PolicyDocExistsError):
        _ingest(store, None, dict(meta), created_by="tester")
    created = _ingest(store, None, dict(meta), created_by="tester", create_new=True)
    assert created["created_document"] is True
    assert created["document_id"] != first["document_id"]


def test_ingest_version_label_conflict(store):
    first = _ingest(store, None, created_by="tester")
    with pytest.raises(PolicyVersionExistsError):
        _ingest(store, ["甲规定。", "乙规定。", "丙规定。"],
                _meta(document_id=first["document_id"]), created_by="tester")


def test_ingest_parse_error_records_failed_job(store):
    first = _ingest(store, None, created_by="tester")
    with pytest.raises(PolicyParseError):
        ingest_upload(store, "坏文件.md", b"   ", dict(_meta(), document_id=first["document_id"]))
    with session_scope() as session:
        job = session.scalar(
            select(PolicyIngestJob).where(PolicyIngestJob.status == "failed").order_by(PolicyIngestJob.id.desc())
        )
    assert job is not None


def test_clauses_filters(store):
    version_id = store.create_draft(_meta(), _compiled(), created_by="tester")
    all_rows = store.clauses(version_id)
    rows = store.clauses(version_id, {"clause_type": "item", "limit": 1})
    assert len(rows) == 1
    assert rows[0]["clause_key"] == all_rows[0]["clause_key"]
    rows = store.clauses(version_id, {"heading_contains": "第二条"})
    assert rows and all("第二条" in row["heading_path"] for row in rows)
    rows = store.clauses(version_id, {"text_contains": "乙规定"})
    assert rows and "乙规定" in rows[0]["text"]


def test_publish_gate_flags_preexisting_table_header_warning(db_engine):
    """编译期记录的表头列数告警，在发布时也必须拦住（不会被 DB 归一化吃掉）。"""
    store = PolicyStore()
    markdown = _markdown()
    meta = _meta()
    body = markdown + "\n| 级别 | 分值 |\n| --- | --- |\n| 国家级 | 7 | 多余 |\n"
    compiled = compile_markdown(body, meta)
    assert any("table_header_mismatch" in warning for warning in compiled.warnings)
    version_id = store.create_draft(meta, compiled, created_by="tester")
    result = store.publish(version_id, actor="admin")
    assert result["ok"] is False
    assert any("table_header_mismatch" in problem for problem in result["problems"])
