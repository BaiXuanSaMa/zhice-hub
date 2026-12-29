# -*- coding: utf-8 -*-
"""政策版本库（v2 契约 3.2 + CR-02/CR-04）。

CR-02 裁决：policy_documents / policy_versions / policy_clauses / policy_tables /
policy_relations / policy_ingest_jobs 的读写 SQL **只在本模块**实现；
data_access/repository.py 不提供 policy CRUD。本模块直接 import C1 的 ORM 模型
与 db.session.session_scope，不写 db/**。

关键设计
1. 每个方法内部开一个 session_scope，事务边界在 publish/rollback 内部，
   调用方不再包事务（契约 3.2 / CR-02）。
2. 版本元信息快照（meta + 编译 warnings）序列化进 policy_versions.notes：
   policy_versions 表没有 role/doc_key 列，而检索/发布门禁需要它们；
   notes 里存 JSON 是有版本兼容兜底的（解析失败按纯文本 notes 处理）。
3. 发布门禁在 publish 内执行 validate_compiled：结构错误与缺文号/生效日都拦截；
   **不自动修改** config/rules/*.json，只返回 affected_packs / rule_hints 提示。
4. 发布/回滚成功都写 audit_log，并 bump POLICY_INDEX_VERSION 使检索缓存失效。
"""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from typing import Any, Callable, ContextManager

from sqlalchemy import func, select

from db.base import utcnow
from db.models import (
    AuditLog,
    PolicyClause,
    PolicyDocument,
    PolicyIngestJob,
    PolicyRelation,
    PolicyTable,
    PolicyVersion,
)
from db.session import session_scope as default_session_scope
from policy.compiler import validate_compiled
from policy.models import (
    CompiledDocument,
    PolicyClause as ClauseData,
    PolicyDocumentMeta,
    PolicyTable as TableData,
)

# 错误码与 HTTP 映射（契约 §10 N-06）
ERROR_HTTP = {
    "NOT_FOUND": 404,
    "CONFLICT": 409,
    "POLICY_DOC_EXISTS": 409,
    "POLICY_PARSE_ERROR": 422,
    "VALIDATION_ERROR": 422,
    "INTERNAL": 500,
}


class PolicyStoreError(Exception):
    code = "INTERNAL"
    http_status = 500

    def __init__(self, message: str, *, detail: dict | None = None):
        super().__init__(message)
        self.detail = dict(detail or {})

    def to_dict(self) -> dict:
        return {"error": {"code": self.code, "message": str(self), "detail": self.detail}}


class PolicyNotFoundError(PolicyStoreError):
    code = "NOT_FOUND"
    http_status = 404


class PolicyDocExistsError(PolicyStoreError):
    code = "POLICY_DOC_EXISTS"
    http_status = 409


class PolicyVersionExistsError(PolicyStoreError):
    code = "CONFLICT"
    http_status = 409


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _as_date(value: Any) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _clause_row(clause: ClauseData, version_id: int) -> PolicyClause:
    return PolicyClause(
        version_id=version_id,
        clause_key=clause.clause_key,
        article_no=clause.article_no or None,
        heading_path=clause.heading_path or None,
        text=clause.text,
        page_from=clause.page_from,
        page_to=clause.page_to,
        parent_id=clause.parent_id,
        clause_type=clause.clause_type,
        order_index=clause.order_index,
        tokens=clause.tokens or None,
        embedding=None,
    )


def _table_row(table: TableData, version_id: int) -> PolicyTable:
    return PolicyTable(
        version_id=version_id,
        table_id=table.table_id,
        caption=table.caption or None,
        headers=list(table.headers),
        rows=[list(row) for row in table.rows],
        page=table.page,
        order_index=table.order_index,
    )


class PolicyStore:
    """policy_* 表的唯一读写入口。"""

    def __init__(self, session_scope: Callable[[], ContextManager] | None = None):
        self._session_scope = session_scope or default_session_scope

    # ------------------------------------------------------------------ 内部

    @staticmethod
    def _pack_notes(meta: PolicyDocumentMeta, warnings: list[str]) -> str:
        payload = {
            "meta": meta.to_dict(),
            "warnings": [str(item) for item in (warnings or [])],
            "user_notes": meta.notes,
        }
        return json.dumps(payload, ensure_ascii=False)

    @staticmethod
    def _unpack_notes(version: PolicyVersion) -> tuple[dict, list[str], str]:
        """从 notes 还原 meta 快照 / 编译 warnings / 用户备注。"""
        raw = (version.notes or "").strip()
        if not raw:
            return {}, [], ""
        try:
            payload = json.loads(raw)
        except ValueError:
            return {}, [], raw
        if not isinstance(payload, dict):
            return {}, [], raw
        warnings = [str(item) for item in (payload.get("warnings") or [])]
        user_notes = str(payload.get("user_notes") or "")
        meta = payload.get("meta") if isinstance(payload.get("meta"), dict) else {}
        return meta, warnings, user_notes

    @staticmethod
    def _meta_of_document(document: PolicyDocument, version: PolicyVersion,
                          snapshot: dict) -> PolicyDocumentMeta:
        meta = PolicyDocumentMeta.from_dict(snapshot)
        meta.document_id = document.id
        meta.pack = document.pack
        meta.title = document.title or meta.title
        meta.doc_no = document.doc_no or ""
        meta.issuer = document.issuer or meta.issuer
        if document.effective_date is not None:
            meta.effective_date = document.effective_date.isoformat()
        meta.source_filename = version.source_filename or meta.source_filename
        meta.source_hash = version.source_hash or meta.source_hash
        meta.parser_version = version.parser_version or meta.parser_version
        return meta

    @staticmethod
    def _serialize_document(document: PolicyDocument) -> dict:
        return {
            "id": document.id,
            "document_id": document.id,
            "pack": document.pack,
            "title": document.title,
            "doc_no": document.doc_no or "",
            "issuer": document.issuer or "",
            "effective_date": document.effective_date.isoformat() if document.effective_date else None,
            "status": document.status,
            "current_version_id": document.current_version_id,
            "created_at": _iso(document.created_at),
        }

    def _serialize_version(self, session, version: PolicyVersion) -> dict:
        document = session.get(PolicyDocument, version.document_id)
        snapshot, warnings, user_notes = self._unpack_notes(version)
        meta = self._meta_of_document(document, version, snapshot) if document else PolicyDocumentMeta.from_dict(snapshot)
        clause_count = session.scalar(
            select(func.count()).select_from(PolicyClause).where(PolicyClause.version_id == version.id)
        ) or 0
        table_count = session.scalar(
            select(func.count()).select_from(PolicyTable).where(PolicyTable.version_id == version.id)
        ) or 0
        relations = session.scalars(
            select(PolicyRelation).where(
                (PolicyRelation.from_version_id == version.id)
                | (PolicyRelation.to_version_id == version.id)
            )
        ).all()
        return {
            "id": version.id,
            "version_id": version.id,
            "document_id": version.document_id,
            "version_label": version.version_label,
            "source_filename": version.source_filename or "",
            "source_hash": version.source_hash or "",
            "page_count": version.page_count,
            "parsed_at": _iso(version.parsed_at),
            "published_at": _iso(version.published_at),
            "status": version.status,
            "parser_version": version.parser_version or "",
            "created_by": version.created_by or "",
            "notes": user_notes,
            "meta": meta.to_dict(),
            "warnings": warnings,
            "clause_count": clause_count,
            "table_count": table_count,
            "relations": [
                {
                    "relation_type": relation.relation_type,
                    "from_version_id": relation.from_version_id,
                    "to_version_id": relation.to_version_id,
                    "note": relation.note or "",
                }
                for relation in relations
            ],
            "document": self._serialize_document(document) if document else None,
        }

    @staticmethod
    def _clause_dict(row: PolicyClause) -> dict:
        return {
            "id": row.id,
            "version_id": row.version_id,
            "clause_key": row.clause_key,
            "article_no": row.article_no or "",
            "heading_path": row.heading_path or "",
            "text": row.text,
            "page_from": row.page_from,
            "page_to": row.page_to,
            "parent_id": row.parent_id,
            "clause_type": row.clause_type or "paragraph",
            "order_index": row.order_index or 0,
            "tokens": row.tokens or "",
        }

    @staticmethod
    def _table_dict(row: PolicyTable) -> dict:
        return {
            "id": row.id,
            "version_id": row.version_id,
            "table_id": row.table_id,
            "caption": row.caption or "",
            "headers": list(row.headers or []),
            "rows": [list(item) for item in (row.rows or [])],
            "page": row.page,
            "order_index": row.order_index or 0,
        }

    def _compiled_document(self, session, version: PolicyVersion) -> CompiledDocument:
        document = session.get(PolicyDocument, version.document_id)
        snapshot, warnings, _user_notes = self._unpack_notes(version)
        meta = self._meta_of_document(document, version, snapshot)
        clauses = session.scalars(
            select(PolicyClause)
            .where(PolicyClause.version_id == version.id)
            .order_by(PolicyClause.order_index, PolicyClause.id)
        ).all()
        tables = session.scalars(
            select(PolicyTable)
            .where(PolicyTable.version_id == version.id)
            .order_by(PolicyTable.order_index, PolicyTable.id)
        ).all()
        relations = session.scalars(
            select(PolicyRelation).where(PolicyRelation.from_version_id == version.id)
        ).all()
        return CompiledDocument(
            meta=meta,
            clauses=[
                ClauseData(
                    clause_key=row.clause_key,
                    text=row.text,
                    article_no=row.article_no or "",
                    heading_path=row.heading_path or "",
                    page_from=row.page_from,
                    page_to=row.page_to,
                    clause_type=row.clause_type or "paragraph",
                    order_index=row.order_index or 0,
                    parent_id=row.parent_id,
                    tokens=row.tokens or "",
                )
                for row in clauses
            ],
            tables=[
                TableData(
                    table_id=row.table_id,
                    caption=row.caption or "",
                    headers=list(row.headers or []),
                    rows=[list(item) for item in (row.rows or [])],
                    page=row.page,
                    order_index=row.order_index or 0,
                )
                for row in tables
            ],
            relations=[
                {
                    "relation_type": row.relation_type,
                    "to_version_id": row.to_version_id,
                    "note": row.note or "",
                }
                for row in relations
            ],
            warnings=list(warnings),
        )

    # ------------------------------------------------------------------ 文档

    def find_document(self, pack: str, doc_no: str | None = None,
                      title: str | None = None) -> dict | None:
        with self._session_scope() as session:
            document = self._find_document(session, pack, doc_no, title)
            return self._serialize_document(document) if document else None

    @staticmethod
    def _find_document(session, pack: str, doc_no: str | None = None,
                       title: str | None = None) -> PolicyDocument | None:
        stmt = select(PolicyDocument).where(PolicyDocument.pack == pack)
        if doc_no:
            stmt = stmt.where(PolicyDocument.doc_no == doc_no)
        elif title:
            stmt = stmt.where(PolicyDocument.title == title)
        else:
            return None
        if not doc_no:
            stmt = stmt.where(PolicyDocument.doc_no.is_(None))
        return session.scalar(stmt)

    def get_document(self, document_id: int) -> dict | None:
        with self._session_scope() as session:
            document = session.get(PolicyDocument, document_id)
            return self._serialize_document(document) if document else None

    def list_documents(self) -> list[dict]:
        with self._session_scope() as session:
            documents = session.scalars(
                select(PolicyDocument).order_by(PolicyDocument.pack, PolicyDocument.id)
            ).all()
            result = []
            for document in documents:
                row = self._serialize_document(document)
                current = session.get(PolicyVersion, document.current_version_id) if document.current_version_id else None
                row["current_version_label"] = current.version_label if current else ""
                row["version_count"] = session.scalar(
                    select(func.count()).select_from(PolicyVersion).where(PolicyVersion.document_id == document.id)
                ) or 0
                result.append(row)
            return result

    def ensure_document(self, meta: PolicyDocumentMeta, create_new: bool = False) -> dict:
        """CR-04：解析/创建文档。

        - 带 document_id：直接用该文档，不存在则 NOT_FOUND；
        - 带 doc_no 且已存在：POLICY_DOC_EXISTS（doc_no 在 DB 唯一，不能重复建文档）；
        - 无 doc_no：按 pack+title 查重，重复同样 POLICY_DOC_EXISTS；
          create_new=true 时允许新建（无文号的同类文档可并存）。
        """
        with self._session_scope() as session:
            if meta.document_id:
                document = session.get(PolicyDocument, int(meta.document_id))
                if not document:
                    raise PolicyNotFoundError("政策文档不存在：" + str(meta.document_id))
                return {"document_id": document.id, "created": False}
            doc_no = (meta.doc_no or "").strip() or None
            title = (meta.title or "").strip() or (meta.doc_key or "").strip()
            existing = self._find_document(session, meta.pack, doc_no, title if not doc_no else None)
            if existing:
                if doc_no or not create_new:
                    raise PolicyDocExistsError(
                        "政策文档已存在：pack=" + meta.pack + "，doc_no=" + str(doc_no or "")
                        + "，title=" + str(title or ""),
                        detail={"document_id": existing.id, "create_new": create_new},
                    )
            document = PolicyDocument(
                pack=meta.pack,
                title=title or "未命名政策文档",
                doc_no=doc_no,
                issuer=(meta.issuer or "").strip() or None,
                effective_date=_as_date(meta.effective_date),
                status="draft",
                created_at=utcnow(),
            )
            session.add(document)
            session.flush()
            return {"document_id": document.id, "created": True}

    # ------------------------------------------------------------------ 版本

    def create_draft(self, meta: PolicyDocumentMeta | dict, compiled: CompiledDocument,
                     created_by: str = "") -> int:
        """落一个 draft 版本并返回 version_id（§3.2 create_draft 语义）。"""
        meta_obj = meta if isinstance(meta, PolicyDocumentMeta) else PolicyDocumentMeta.from_dict(meta)
        if not compiled.clauses:
            raise PolicyStoreError("拒绝写入空条款版本", detail={"problems": ["empty_clause"]})
        with self._session_scope() as session:
            document_id = int(meta_obj.document_id) if meta_obj.document_id else 0
            if not document_id:
                existing = self._find_document(
                    session, meta_obj.pack, (meta_obj.doc_no or "").strip() or None,
                    (meta_obj.title or "").strip() or None,
                )
                if existing is not None:
                    document_id = existing.id
                else:
                    document = PolicyDocument(
                        pack=meta_obj.pack,
                        title=(meta_obj.title or "").strip() or "未命名政策文档",
                        doc_no=(meta_obj.doc_no or "").strip() or None,
                        issuer=(meta_obj.issuer or "").strip() or None,
                        effective_date=_as_date(meta_obj.effective_date),
                        status="draft",
                        created_at=utcnow(),
                    )
                    session.add(document)
                    session.flush()
                    document_id = document.id
            document = session.get(PolicyDocument, document_id)
            if not document:
                raise PolicyNotFoundError("政策文档不存在：" + str(document_id))
            # 新版本时回填空缺的文档元信息（不覆盖已有正式文号/生效日）
            if not document.title and meta_obj.title:
                document.title = meta_obj.title
            if not document.doc_no and (meta_obj.doc_no or "").strip():
                document.doc_no = meta_obj.doc_no.strip()
            if not document.issuer and meta_obj.issuer:
                document.issuer = meta_obj.issuer
            if document.effective_date is None and _as_date(meta_obj.effective_date):
                document.effective_date = _as_date(meta_obj.effective_date)

            label = (meta_obj.version_label or "").strip() or "2026.1"
            if session.scalar(
                select(PolicyVersion).where(
                    PolicyVersion.document_id == document.id,
                    PolicyVersion.version_label == label,
                )
            ):
                raise PolicyVersionExistsError(
                    "版本号已存在：" + label,
                    detail={"document_id": document.id, "version_label": label},
                )
            meta_obj.document_id = document.id
            version = PolicyVersion(
                document_id=document.id,
                version_label=label,
                source_filename=compiled.meta.source_filename or meta_obj.source_filename or None,
                source_hash=compiled.meta.source_hash or meta_obj.source_hash or None,
                page_count=_page_count(compiled),
                parsed_at=utcnow(),
                status="draft",
                parser_version=compiled.meta.parser_version or meta_obj.parser_version,
                notes=self._pack_notes(meta_obj, compiled.warnings),
                created_by=created_by or None,
            )
            session.add(version)
            session.flush()
            for clause in compiled.clauses:
                session.add(_clause_row(clause, version.id))
            for table in compiled.tables:
                session.add(_table_row(table, version.id))
            for relation in compiled.relations:
                session.add(PolicyRelation(
                    from_version_id=version.id,
                    to_version_id=None,
                    relation_type=str(relation.get("relation_type") or "related"),
                    note=str(relation.get("note") or "")[:500] or None,
                ))
            session.add(AuditLog(
                actor_id=created_by or None,
                action="policy.create_draft",
                target="policy_version:" + str(version.id),
                detail={
                    "document_id": document.id,
                    "version_label": label,
                    "clause_count": len(compiled.clauses),
                    "table_count": len(compiled.tables),
                },
                created_at=utcnow(),
            ))
            return version.id

    def get_version(self, version_id: int) -> dict | None:
        with self._session_scope() as session:
            version = session.get(PolicyVersion, int(version_id))
            return self._serialize_version(session, version) if version else None

    def list_versions(self, document_id: int) -> list[dict]:
        with self._session_scope() as session:
            versions = session.scalars(
                select(PolicyVersion)
                .where(PolicyVersion.document_id == int(document_id))
                .order_by(PolicyVersion.id.desc())
            ).all()
            return [self._serialize_version(session, version) for version in versions]

    def current_version(self, document_id: int) -> dict | None:
        with self._session_scope() as session:
            document = session.get(PolicyDocument, int(document_id))
            if not document or not document.current_version_id:
                return None
            version = session.get(PolicyVersion, document.current_version_id)
            return self._serialize_version(session, version) if version else None

    def clauses(self, version_id: int, filters: dict | None = None) -> list[dict]:
        filters = dict(filters or {})
        with self._session_scope() as session:
            stmt = select(PolicyClause).where(PolicyClause.version_id == int(version_id))
            clause_type = filters.get("clause_type")
            if clause_type:
                stmt = stmt.where(PolicyClause.clause_type == clause_type)
            article_no = filters.get("article_no")
            if article_no:
                stmt = stmt.where(PolicyClause.article_no.contains(str(article_no)))
            heading = filters.get("heading_contains")
            if heading:
                stmt = stmt.where(PolicyClause.heading_path.contains(str(heading)))
            text = filters.get("text_contains")
            if text:
                stmt = stmt.where(PolicyClause.text.contains(str(text)))
            limit = filters.get("limit")
            stmt = stmt.order_by(PolicyClause.order_index, PolicyClause.id)
            if limit:
                stmt = stmt.limit(int(limit))
            return [self._clause_dict(row) for row in session.scalars(stmt).all()]

    def tables(self, version_id: int) -> list[dict]:
        with self._session_scope() as session:
            rows = session.scalars(
                select(PolicyTable)
                .where(PolicyTable.version_id == int(version_id))
                .order_by(PolicyTable.order_index, PolicyTable.id)
            ).all()
            return [self._table_dict(row) for row in rows]

    def compiled_document(self, version_id: int) -> CompiledDocument | None:
        with self._session_scope() as session:
            version = session.get(PolicyVersion, int(version_id))
            return self._compiled_document(session, version) if version else None

    # ------------------------------------------------------------------ 发布 / 回滚

    def publish(self, version_id: int, actor: str = "") -> dict:
        """发布版本：归档旧版、置为 published、更新 current_version_id、审计、失效索引。"""
        with self._session_scope() as session:
            version = session.get(PolicyVersion, int(version_id))
            if not version:
                raise PolicyNotFoundError("政策版本不存在：" + str(version_id))
            document = session.get(PolicyDocument, version.document_id)
            if not document:
                raise PolicyNotFoundError("政策文档不存在：" + str(version.document_id))
            if version.status == "published" and document.current_version_id == version.id:
                return {
                    "ok": True,
                    "already_published": True,
                    "document_id": document.id,
                    "version_id": version.id,
                    "current_version_id": document.current_version_id,
                }
            if version.status == "archived":
                return {
                    "ok": False,
                    "error": "VALIDATION_ERROR",
                    "version_id": version.id,
                    "document_id": document.id,
                    "problems": ["已归档版本不能直接发布；如需恢复历史版本请用 rollback"],
                }
            compiled = self._compiled_document(session, version)
            report = validate_compiled(compiled)
            if not report.can_publish:
                return {
                    "ok": False,
                    "error": "POLICY_PARSE_ERROR",
                    "version_id": version.id,
                    "document_id": document.id,
                    "problems": report.messages(only_blocking=True),
                    "warnings": report.messages(),
                }
            archived_version_ids: list[int] = []
            for other in session.scalars(
                select(PolicyVersion).where(
                    PolicyVersion.document_id == document.id,
                    PolicyVersion.status == "published",
                )
            ).all():
                if other.id == version.id:
                    continue
                other.status = "archived"
                archived_version_ids.append(other.id)
            previous_current = document.current_version_id
            version.status = "published"
            version.published_at = utcnow()
            document.current_version_id = version.id
            document.status = "published"
            session.add(AuditLog(
                actor_id=actor or None,
                action="policy.publish",
                target="policy_version:" + str(version.id),
                detail={
                    "document_id": document.id,
                    "version_label": version.version_label,
                    "previous_current_version_id": previous_current,
                    "archived_version_ids": archived_version_ids,
                    "parser_version": version.parser_version,
                },
                created_at=utcnow(),
            ))
            payload = {
                "ok": True,
                "already_published": False,
                "document_id": document.id,
                "version_id": version.id,
                "current_version_id": version.id,
                "archived_version_ids": archived_version_ids,
                "affected_packs": [document.pack],
                "rule_hints": self._rule_hints([document.pack]),
            }
        from policy.retrieval import bump_index_version

        payload["index_version"] = bump_index_version()
        return payload

    def rollback(self, version_id: int, actor: str = "") -> dict:
        """回滚到指定历史版本（version_id 是目标版本，CR-04 语义）。"""
        with self._session_scope() as session:
            target = session.get(PolicyVersion, int(version_id))
            if not target:
                raise PolicyNotFoundError("目标政策版本不存在：" + str(version_id))
            document = session.get(PolicyDocument, target.document_id)
            if not document:
                raise PolicyNotFoundError("政策文档不存在：" + str(target.document_id))
            if target.status not in ("published", "archived"):
                return {
                    "ok": False,
                    "error": "VALIDATION_ERROR",
                    "version_id": target.id,
                    "document_id": document.id,
                    "problems": ["只能回滚到已发布/已归档版本；draft 版本请先 publish"],
                }
            if document.current_version_id == target.id and target.status == "published":
                return {
                    "ok": True,
                    "already_current": True,
                    "document_id": document.id,
                    "version_id": target.id,
                    "current_version_id": target.id,
                }
            compiled = self._compiled_document(session, target)
            report = validate_compiled(compiled)
            if not report.can_publish:
                return {
                    "ok": False,
                    "error": "POLICY_PARSE_ERROR",
                    "version_id": target.id,
                    "document_id": document.id,
                    "problems": report.messages(only_blocking=True),
                    "warnings": report.messages(),
                }
            archived_version_ids: list[int] = []
            for other in session.scalars(
                select(PolicyVersion).where(
                    PolicyVersion.document_id == document.id,
                    PolicyVersion.status == "published",
                )
            ).all():
                if other.id == target.id:
                    continue
                other.status = "archived"
                archived_version_ids.append(other.id)
            previous_current = document.current_version_id
            target.status = "published"
            target.published_at = target.published_at or utcnow()
            document.current_version_id = target.id
            document.status = "published"
            session.add(PolicyRelation(
                from_version_id=previous_current,
                to_version_id=target.id,
                relation_type="rollback",
                note=("rollback to " + target.version_label + " by " + (actor or "system"))[:500],
            ))
            session.add(AuditLog(
                actor_id=actor or None,
                action="policy.rollback",
                target="policy_version:" + str(target.id),
                detail={
                    "document_id": document.id,
                    "target_version_label": target.version_label,
                    "previous_current_version_id": previous_current,
                    "archived_version_ids": archived_version_ids,
                },
                created_at=utcnow(),
            ))
            payload = {
                "ok": True,
                "already_current": False,
                "document_id": document.id,
                "version_id": target.id,
                "current_version_id": target.id,
                "archived_version_ids": archived_version_ids,
                "affected_packs": [document.pack],
                "rule_hints": self._rule_hints([document.pack]),
            }
        from policy.retrieval import bump_index_version

        payload["index_version"] = bump_index_version()
        return payload

    def rollback_document(self, document_id: int, target_version_id: int, actor: str = "") -> dict:
        """CR-04：POST /api/policy/documents/{id}/rollback 的存储层实现。"""
        with self._session_scope() as session:
            target = session.get(PolicyVersion, int(target_version_id))
            if not target or target.document_id != int(document_id):
                raise PolicyNotFoundError(
                    "目标版本不属于该文档：document_id=" + str(document_id)
                    + "，target_version_id=" + str(target_version_id)
                )
        return self.rollback(target_version_id, actor=actor)

    # ------------------------------------------------------------------ 审计 / 导入任务

    def record_ingest_job(self, document_id: int | None, version_id: int | None,
                          status: str, log: str = "") -> int:
        with self._session_scope() as session:
            job = PolicyIngestJob(
                document_id=document_id,
                version_id=version_id,
                status=status,
                log=(log or "")[:4000] or None,
                created_at=utcnow(),
                finished_at=None if status == "pending" else utcnow(),
            )
            session.add(job)
            session.flush()
            return job.id

    @staticmethod
    def _rule_hints(packs: list[str]) -> list[dict]:
        mapping = {
            "sutuo": "config/rules/sutuo_rules.json",
            "sutuo_diff": "config/rules/sutuo_diff.json",
            "workload": "config/rules/teacher_workload.json",
        }
        hints: list[dict] = []
        for pack in packs:
            file = mapping.get(pack)
            hints.append({
                "pack": pack,
                "file": file or "",
                "note": ("规则 JSON 不自动修改：确认 diff 后人工同步并跑 check_policy.py --check"
                         if file else "该政策包没有对应规则 JSON"),
            })
        return hints


def _page_count(compiled: CompiledDocument) -> int | None:
    pages = [
        page
        for clause in compiled.clauses
        for page in (clause.page_from, clause.page_to)
        if page
    ]
    pages.extend(table.page for table in compiled.tables if table.page)
    return max(pages) if pages else None


# 供 API 层 import 的错误码表
__all__ = [
    "PolicyStore",
    "PolicyStoreError",
    "PolicyNotFoundError",
    "PolicyDocExistsError",
    "PolicyVersionExistsError",
    "ERROR_HTTP",
]
