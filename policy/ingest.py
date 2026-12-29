# -*- coding: utf-8 -*-
"""政策导入（v2 契约 3.2 + CR-04）：编译 -> 解析/创建文档 -> 落 draft -> diff -> 记录任务。

ingest_upload 的文档语义（CR-04）：
- meta.document_id 有值：给该文档建新版本；
- 无 document_id 且 doc_no 已存在：抛 PolicyDocExistsError（对应 API 409 POLICY_DOC_EXISTS）；
- 无 doc_no：按 pack+title 查重，重复同样 409；请求带 create_new=true 才新建。
返回 {document_id, version_id, diff, warnings, status, created_document, job_id}。
"""
from __future__ import annotations

import json
from pathlib import Path

from policy.compiler import compile_file
from policy.diff import PolicyDiff, diff_versions
from policy.models import CompiledDocument, PolicyParseError
from policy.store import PolicyStore, PolicyStoreError


def _empty_document(compiled: CompiledDocument) -> dict:
    """首次导入时的"旧版本"占位：只有 meta，没有条款/表格。"""
    return {
        "meta": compiled.meta.to_dict(),
        "clauses": [],
        "tables": [],
    }


def _diff_payload(diff: PolicyDiff) -> dict:
    return diff.to_dict() if hasattr(diff, "to_dict") else dict(diff)


def ingest_upload(store: PolicyStore, filename: str, data: bytes, meta: dict,
                  created_by: str = "", create_new: bool = False) -> dict:
    """上传/导入一份政策文件。编译失败抛 PolicyParseError，文档冲突抛 PolicyDocExistsError。"""
    if store is None:
        raise TypeError("ingest_upload 需要 PolicyStore 实例")
    meta_dict = dict(meta or {})
    requested_document_id = meta_dict.get("document_id")

    try:
        compiled = compile_file(filename, data, meta_dict)
    except PolicyParseError as exc:
        try:
            store.record_ingest_job(
                document_id=int(requested_document_id) if requested_document_id else None,
                version_id=None,
                status="failed",
                log=json.dumps(exc.to_dict(), ensure_ascii=False),
            )
        except Exception:  # noqa: BLE001 - 任务记录失败不能盖住解析错误
            pass
        raise

    try:
        resolved = store.ensure_document(compiled.meta, create_new=create_new)
    except PolicyStoreError as exc:
        try:
            store.record_ingest_job(
                document_id=(exc.detail or {}).get("document_id"),
                version_id=None,
                status="failed",
                log=json.dumps(exc.to_dict(), ensure_ascii=False),
            )
        except Exception:  # noqa: BLE001
            pass
        raise

    document_id = int(resolved["document_id"])
    compiled.meta.document_id = document_id
    # diff 基线：优先"当前已发布版本"，没有发布过则与最近一个版本比
    base_version = store.current_version(document_id)
    if base_version is None:
        versions = store.list_versions(document_id)
        base_version = versions[0] if versions else None
    old_compiled = store.compiled_document(base_version["id"]) if base_version else None
    version_id = store.create_draft(compiled.meta, compiled, created_by=created_by)
    diff = diff_versions(old_compiled if old_compiled else _empty_document(compiled), compiled)
    job_id = store.record_ingest_job(
        document_id=document_id,
        version_id=version_id,
        status="succeeded",
        log=json.dumps(
            {"warnings": compiled.warnings, "diff": diff.get("summary") or {}},
            ensure_ascii=False,
        ),
    )
    return {
        "document_id": document_id,
        "version_id": version_id,
        "diff": diff,
        "warnings": list(compiled.warnings),
        "status": "draft",
        "created_document": bool(resolved.get("created")),
        "job_id": job_id,
    }


def ingest_file(store: PolicyStore, path: str | Path, meta: dict,
                created_by: str = "", create_new: bool = False) -> dict:
    """按文件路径导入（脚本/命令行用）。"""
    source = Path(path)
    return ingest_upload(store, source.name, source.read_bytes(), meta,
                         created_by=created_by, create_new=create_new)


__all__ = ["ingest_upload", "ingest_file"]
