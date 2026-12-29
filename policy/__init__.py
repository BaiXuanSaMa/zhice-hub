# -*- coding: utf-8 -*-
"""政策平台（v2 契约 3.1~3.3）：编译 / 版本库 / diff / 检索 / 重排 / 校验 / 指引。

对外入口（API 层与 Agent 层只依赖这些）：
  compile_file / compile_markdown / compile_docx / compile_pdf / validate_compiled
  PolicyStore / ingest_upload / diff_versions
  search / rerank / index_stats / bump_index_version
  verify_answer
  list_playbooks / generate_guidance

注意：PolicyStore 依赖 db.models + db.session（CR-02：policy_* 表 SQL 由本包独占），
编译 / diff / 检索 / 校验 / 指引都不依赖数据库，可独立运行与单测。
"""
from __future__ import annotations

from policy.compiler import (
    compile_docx,
    compile_file,
    compile_markdown,
    compile_path,
    compile_pdf,
    make_tokens,
    sha256_hex,
    validate_compiled,
)
from policy.diff import PolicyDiff, diff_versions
from policy.guidance import generate_guidance, list_playbooks
from policy.models import (
    CompiledDocument,
    PolicyClause,
    PolicyDocumentMeta,
    PolicyParseError,
    PolicyTable,
    ValidationIssue,
    ValidationReport,
)
from policy.retrieval import (
    bump_index_version,
    get_index,
    index_of_documents,
    index_stats,
    index_version,
    rebuild_index,
    rerank,
    search,
    search_documents,
)
from policy.verify import verify_answer

__all__ = [
    "compile_file",
    "compile_markdown",
    "compile_docx",
    "compile_pdf",
    "compile_path",
    "validate_compiled",
    "make_tokens",
    "sha256_hex",
    "CompiledDocument",
    "PolicyClause",
    "PolicyDocumentMeta",
    "PolicyParseError",
    "PolicyTable",
    "ValidationIssue",
    "ValidationReport",
    "PolicyDiff",
    "diff_versions",
    "search",
    "rerank",
    "get_index",
    "rebuild_index",
    "index_of_documents",
    "search_documents",
    "index_stats",
    "index_version",
    "bump_index_version",
    "verify_answer",
    "list_playbooks",
    "generate_guidance",
    "get_store",
    "PolicyStore",
    "ingest_upload",
]


def get_store(*args, **kwargs):
    """延迟导入 PolicyStore：避免只用编译/检索时被 SQLAlchemy 依赖卡住。"""
    from policy.store import PolicyStore

    return PolicyStore(*args, **kwargs)


def __getattr__(name: str):
    """按需暴露依赖数据库的入口（PolicyStore / ingest_upload）。"""
    if name == "PolicyStore":
        from policy.store import PolicyStore

        return PolicyStore
    if name == "ingest_upload":
        from policy.ingest import ingest_upload

        return ingest_upload
    raise AttributeError("module 'policy' has no attribute " + repr(name))
