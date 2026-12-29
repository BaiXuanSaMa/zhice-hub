# -*- coding: utf-8 -*-
"""政策平台数据模型（v2 契约 3.1）。

所有模型都提供 to_dict / from_dict，原因是三处都要用到同一份结构：
1. PolicyStore 用 JSON 快照 + 规范表双写持久化编译结果；
2. API 层直接把 dict 序列化给前端；
3. diff 只比较 dict，不依赖 ORM 与数据库方言。

设计约束：不 import 任何数据库/第三方库，保证 compiler 可离线单测。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# 编译器版本写进 policy_versions.parser_version，重建索引时可判断是否要重编译
PARSER_VERSION = "policy-compiler-2026.1"

# 条款类型：正文条目 / 步骤 / 段落 / 注释说明 / 常见问答 / 条标题
CLAUSE_TYPES = ("article", "item", "step", "paragraph", "note", "faq")

# 版本关系类型（policy_relations.relation_type）
RELATION_TYPES = ("supersedes", "amends", "related", "derived_from", "rollback")

POLICY_STATUSES = ("draft", "published", "archived")

# 发布门禁错误码（API 层映射到 POLICY_PARSE_ERROR / VALIDATION_ERROR）
ISSUE_CODES = (
    "empty_document",
    "empty_clause",
    "duplicate_clause_key",
    "table_header_mismatch",
    "table_empty",
    "score_not_numeric",
    "missing_doc_no",
    "missing_effective_date",
    "missing_title",
    "duplicate_table_id",
    "unknown_meta",
)


class PolicyParseError(ValueError):
    """政策文件无法编译（空文本 / 空条款 / 重复 key / 编码损坏）。"""

    def __init__(self, message: str, *, source: str = "", problems: list[str] | None = None):
        super().__init__(message)
        self.source = source
        self.problems = list(problems or [])

    def to_dict(self) -> dict:
        return {
            "error": "POLICY_PARSE_ERROR",
            "message": str(self),
            "source": self.source,
            "problems": self.problems,
        }


def _as_str(value: Any, default: str = "") -> str:
    if value is None:
        return default
    return str(value).strip()


def _as_opt_str(value: Any) -> str | None:
    text = _as_str(value)
    return text or None


def _as_int(value: Any) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


@dataclass
class PolicyDocumentMeta:
    """政策文档元信息（对应 policy_documents + policy_versions 的公共字段）。"""

    pack: str
    title: str = ""
    doc_no: str = ""
    issuer: str = ""
    effective_date: str | None = None
    source_filename: str = ""
    source_hash: str = ""
    parser_version: str = PARSER_VERSION
    doc_key: str = ""
    role: str = "policy"
    version_label: str = "2026.1"
    notes: str = ""
    # CR-04：有 document_id → 给该文档建新版本；无则按 doc_no / pack+title 查重
    document_id: int | None = None

    def key_part(self) -> str:
        """clause_key 里的文档标识：优先文号，没有文号时退回稳定 slug。

        官方新版文件常以"即将印发版"入库、暂未拿到文号，若直接用空串
        会拼出 "sutuo::第九条:12" 这种不可读的 key，所以用 doc_key 兜底。
        缺文号本身仍由发布门禁拦截（见 compiler.validate_compiled）。
        """
        return self.doc_no or self.doc_key or self.source_filename or self.title or "doc"

    def to_dict(self) -> dict:
        return {
            "pack": self.pack,
            "title": self.title,
            "doc_no": self.doc_no,
            "issuer": self.issuer,
            "effective_date": self.effective_date,
            "source_filename": self.source_filename,
            "source_hash": self.source_hash,
            "parser_version": self.parser_version,
            "doc_key": self.doc_key,
            "role": self.role,
            "version_label": self.version_label,
            "notes": self.notes,
            "document_id": self.document_id,
        }

    @classmethod
    def from_dict(cls, data: dict | None) -> "PolicyDocumentMeta":
        data = dict(data or {})
        return cls(
            pack=_as_str(data.get("pack")),
            title=_as_str(data.get("title")),
            doc_no=_as_str(data.get("doc_no")),
            issuer=_as_str(data.get("issuer")),
            effective_date=_as_opt_str(data.get("effective_date")),
            source_filename=_as_str(data.get("source_filename")),
            source_hash=_as_str(data.get("source_hash")),
            parser_version=_as_str(data.get("parser_version")) or PARSER_VERSION,
            doc_key=_as_str(data.get("doc_key")),
            role=_as_str(data.get("role"), "policy"),
            version_label=_as_str(data.get("version_label"), "2026.1"),
            notes=_as_str(data.get("notes")),
            document_id=_as_int(data.get("document_id")),
        )


@dataclass
class PolicyClause:
    """一条可检索、可引用的条款。"""

    clause_key: str
    text: str
    article_no: str = ""
    heading_path: str = ""
    page_from: int | None = None
    page_to: int | None = None
    clause_type: str = "paragraph"
    order_index: int = 0
    parent_id: int | None = None
    tokens: str = ""

    def normalized_text(self) -> str:
        return " ".join((self.text or "").split())

    def to_dict(self) -> dict:
        return {
            "clause_key": self.clause_key,
            "article_no": self.article_no,
            "heading_path": self.heading_path,
            "text": self.text,
            "page_from": self.page_from,
            "page_to": self.page_to,
            "clause_type": self.clause_type,
            "order_index": self.order_index,
            "parent_id": self.parent_id,
            "tokens": self.tokens,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "PolicyClause":
        return cls(
            clause_key=_as_str(data.get("clause_key")),
            text=_as_str(data.get("text")),
            article_no=_as_str(data.get("article_no")),
            heading_path=_as_str(data.get("heading_path")),
            page_from=_as_int(data.get("page_from")),
            page_to=_as_int(data.get("page_to")),
            clause_type=_as_str(data.get("clause_type"), "paragraph"),
            order_index=_as_int(data.get("order_index")) or 0,
            parent_id=_as_int(data.get("parent_id")),
            tokens=_as_str(data.get("tokens")),
        )


@dataclass
class PolicyTable:
    """政策正文中的表格。rows 为字符串二维数组，合并单元格已做向下填充。"""

    table_id: str
    caption: str = ""
    headers: list[str] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)
    page: int | None = None
    order_index: int = 0

    def column_count(self) -> int:
        return len(self.headers) or max((len(row) for row in self.rows), default=0)

    def header_consistent(self) -> bool:
        count = len(self.headers)
        if count <= 0:
            return False
        return all(len(row) == count for row in self.rows)

    def to_dict(self) -> dict:
        return {
            "table_id": self.table_id,
            "caption": self.caption,
            "headers": list(self.headers),
            "rows": [list(row) for row in self.rows],
            "page": self.page,
            "order_index": self.order_index,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "PolicyTable":
        rows = [
            [ _as_str(cell) for cell in row ]
            for row in (data.get("rows") or [])
            if isinstance(row, (list, tuple))
        ]
        return cls(
            table_id=_as_str(data.get("table_id")),
            caption=_as_str(data.get("caption")),
            headers=[_as_str(cell) for cell in (data.get("headers") or [])],
            rows=rows,
            page=_as_int(data.get("page")),
            order_index=_as_int(data.get("order_index")) or 0,
        )


@dataclass
class CompiledDocument:
    """一次编译的完整结果：元信息 + 条款 + 表格 + 关系 + 告警。"""

    meta: PolicyDocumentMeta
    clauses: list[PolicyClause] = field(default_factory=list)
    tables: list[PolicyTable] = field(default_factory=list)
    relations: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def clause_keys(self) -> list[str]:
        return [clause.clause_key for clause in self.clauses]

    def table_ids(self) -> list[str]:
        return [table.table_id for table in self.tables]

    def to_dict(self) -> dict:
        return {
            "meta": self.meta.to_dict(),
            "clauses": [clause.to_dict() for clause in self.clauses],
            "tables": [table.to_dict() for table in self.tables],
            "relations": list(self.relations),
            "warnings": list(self.warnings),
        }

    @classmethod
    def from_dict(cls, data: dict | None) -> "CompiledDocument":
        data = dict(data or {})
        return cls(
            meta=PolicyDocumentMeta.from_dict(data.get("meta")),
            clauses=[PolicyClause.from_dict(row) for row in (data.get("clauses") or [])],
            tables=[PolicyTable.from_dict(row) for row in (data.get("tables") or [])],
            relations=list(data.get("relations") or []),
            warnings=[_as_str(item) for item in (data.get("warnings") or [])],
        )


@dataclass
class ValidationIssue:
    """一条校验结果。

    severity: error  → check_policy 失败、禁止发布
              warning→ 只提示；若 publish_blocking 为真则仍禁止发布
    publish_blocking: 是否阻断 publish；用于"缺文号/生效日"这类
                      来源暂时没有、但正式发布前必须补上的项。
    """

    code: str
    message: str
    severity: str = "error"
    publish_blocking: bool = True
    clause_key: str = ""
    table_id: str = ""

    def to_dict(self) -> dict:
        return {
            "code": self.code,
            "message": self.message,
            "severity": self.severity,
            "publish_blocking": self.publish_blocking,
            "clause_key": self.clause_key,
            "table_id": self.table_id,
        }


@dataclass
class ValidationReport:
    issues: list[ValidationIssue] = field(default_factory=list)

    @property
    def errors(self) -> list[ValidationIssue]:
        return [issue for issue in self.issues if issue.severity == "error"]

    @property
    def warnings(self) -> list[ValidationIssue]:
        return [issue for issue in self.issues if issue.severity == "warning"]

    @property
    def publish_blockers(self) -> list[ValidationIssue]:
        return [issue for issue in self.issues if issue.publish_blocking]

    @property
    def ok(self) -> bool:
        return not self.errors

    @property
    def can_publish(self) -> bool:
        return not self.publish_blockers

    def messages(self, *, only_blocking: bool = False) -> list[str]:
        picked = self.publish_blockers if only_blocking else self.issues
        return [f"[{issue.code}] {issue.message}" for issue in picked]

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "can_publish": self.can_publish,
            "errors": [issue.to_dict() for issue in self.errors],
            "warnings": [issue.to_dict() for issue in self.warnings],
            "issues": [issue.to_dict() for issue in self.issues],
        }
