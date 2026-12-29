# -*- coding: utf-8 -*-
"""政策平台端点（契约 §5.2 + CR-04/CR-05）。"""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Query, Request

from api import config, services
from api.deps import AdminUser, CurrentUser, TeacherUser, audit_forbidden
from api.errors import ApiError
from api.schemas import RollbackRequest

router = APIRouter(prefix="/api/policy", tags=["policy"])

_POLICY_VERSION_CHOICES = ("published", "archived", "all")


async def _read_policy_upload(request: Request, *,
                              require_meta: bool = True) -> tuple[str, bytes, dict]:
    """解析 multipart 政策上传：返回 (filename, data, meta)。

    require_meta=False 时（给已有文档加版本）pack/title 由文档补齐，不强制表单提供。
    """
    content_type = request.headers.get("content-type", "")
    if "multipart/form-data" not in content_type:
        raise ApiError(422, "VALIDATION_ERROR", "请使用 multipart/form-data 上传政策文件")
    form = await request.form()
    upload = form.get("file")
    if upload is None or not hasattr(upload, "read"):
        raise ApiError(422, "VALIDATION_ERROR", "缺少政策文件字段 file")
    filename = str(getattr(upload, "filename", "") or "policy.md")
    extension = ("." + filename.rsplit(".", 1)[-1].lower()) if "." in filename else ""
    if extension not in config.policy_upload_extensions():
        allowed = " / ".join(config.policy_upload_extensions())
        raise ApiError(422, "VALIDATION_ERROR", f"不支持的文件类型 {extension or '(无扩展名)'}，仅支持 {allowed}")
    content_type = str(getattr(upload, "content_type", "") or "").lower().split(";")[0].strip()
    allowed_mimes = {
        ".pdf": {"application/pdf", "application/octet-stream"},
        ".docx": {"application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                  "application/octet-stream"},
        ".md": {"text/markdown", "text/plain", "application/octet-stream"},
    }.get(extension, set())
    if content_type and allowed_mimes and content_type not in allowed_mimes:
        raise ApiError(422, "VALIDATION_ERROR", f"文件 MIME 类型不匹配：{content_type}")
    data = await upload.read()
    if len(data) > config.upload_max_bytes():
        raise ApiError(413, "VALIDATION_ERROR", "文件超过 20MB 上限")
    meta_keys = ("pack", "title", "doc_no", "issuer", "effective_date")
    meta = {}
    for key in meta_keys:
        value = form.get(key)
        if value is not None and str(value).strip():
            meta[key] = str(value).strip()
    if require_meta and (not meta.get("pack") or not meta.get("title")):
        raise ApiError(422, "VALIDATION_ERROR", "pack 与 title 为必填项")
    if meta.get("effective_date"):
        try:
            date.fromisoformat(meta["effective_date"])
        except ValueError as exc:
            raise ApiError(422, "VALIDATION_ERROR", "effective_date 必须是 YYYY-MM-DD") from exc
    return filename, data, meta


def _form_flag(form, key: str) -> bool:
    return str(form.get(key) or "").strip().lower() in ("1", "true", "yes", "on")


@router.get("/documents")
def documents(user: TeacherUser) -> dict:
    return services.policy_documents()


@router.get("/documents/{document_id}/versions")
def versions(document_id: int, user: TeacherUser) -> dict:
    return services.policy_versions(document_id)


@router.post("/documents", status_code=201)
async def create_document(request: Request, user: AdminUser) -> dict:
    """CR-04：新建政策文档 + 首个 draft 版本。"""
    filename, data, meta = await _read_policy_upload(request)
    form = await request.form()
    create_new = _form_flag(form, "create_new")
    return services.policy_ingest(filename, data, meta, created_by=user.user_id,
                                  create_new=create_new)


@router.post("/documents/{document_id}/versions", status_code=201)
async def add_version(document_id: int, request: Request, user: AdminUser) -> dict:
    """CR-04：给已有文档上传新版本（不承担首次建文档）。"""
    document = services.get_store().get_document(document_id)
    if document is None:
        raise ApiError(404, "NOT_FOUND", f"政策文档不存在：{document_id}")
    filename, data, meta = await _read_policy_upload(request, require_meta=False)
    form = await request.form()
    for key in ("version_label", "notes", "parser_version"):
        value = form.get(key)
        if value is not None and str(value).strip():
            meta[key] = str(value).strip()
    meta["document_id"] = document_id
    meta.setdefault("pack", document.get("pack") or "")
    meta.setdefault("title", document.get("title") or "")
    meta.setdefault("doc_no", document.get("doc_no") or "")
    meta.setdefault("issuer", document.get("issuer") or "")
    if meta.get("effective_date") in (None, ""):
        meta["effective_date"] = document.get("effective_date") or ""
    if not meta.get("version_label"):
        from datetime import datetime, timezone

        meta["version_label"] = datetime.now(timezone.utc).strftime("draft-%Y%m%d-%H%M%S")
    return services.policy_ingest(filename, data, meta, created_by=user.user_id)


@router.get("/versions/{version_id}/diff")
def version_diff(version_id: int, user: AdminUser) -> dict:
    return services.policy_diff(version_id)


@router.post("/versions/{version_id}/publish")
def publish(version_id: int, user: AdminUser) -> dict:
    return services.policy_publish(version_id, actor=user.user_id)


@router.post("/documents/{document_id}/rollback")
def rollback(document_id: int, body: RollbackRequest, user: AdminUser) -> dict:
    return services.policy_rollback(document_id, body.target_version_id, actor=user.user_id)


@router.get("/search")
def search(request: Request, user: CurrentUser,
           q: str = Query(min_length=1),
           version: str = Query(default="published")) -> dict:
    """CR-04：非 admin 只能检索 published。"""
    normalized = (version or "published").strip()
    if normalized not in _POLICY_VERSION_CHOICES and not normalized.isdigit():
        raise ApiError(422, "VALIDATION_ERROR",
                       "version 只能是 published / archived / all / <version_id>")
    if normalized != "published" and user.role != "admin":
        audit_forbidden(request, user, action="policy.search.version.deny",
                        target=f"policy_search:{normalized}",
                        message="非管理员只能检索已发布版本")
    return services.policy_search(q, normalized)


@router.get("/guidance")
def guidance(user: TeacherUser, task: str = "") -> dict:
    return services.policy_guidance(task)