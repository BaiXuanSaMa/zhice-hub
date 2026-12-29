# -*- coding: utf-8 -*-
"""政策编译器测试：MD / DOCX / PDF 解析、条款 key、表格、发布门禁校验。"""
from __future__ import annotations

import hashlib
import io

import pytest

from policy.compiler import (
    compile_docx,
    compile_file,
    compile_markdown,
    compile_pdf,
    validate_compiled,
)
from policy.models import CompiledDocument, PolicyClause, PolicyParseError, PolicyTable

SAMPLE_MD = """# 测试办法（2026 年修订）

> 来源：测试用制度文件，仅用于单测。

## 一、总则（第一条）

- 第一条 为规范管理，制定本办法。
- 同一作品只计最高分；不得重复计分。

## 二、计分（第二至三条）

### 表 1 竞赛计分

| 级别 | 奖项 | 分值 |
| --- | --- | --- |
| 国家级 | 一等奖 | 7 |
| 省级 | 一等奖 | 5 |

- 第三条 其他情形由学院认定。

## 三、常见问题

- 问：可以重复计分吗？
- 答：同一作品只计最高。
"""

META = {
    "pack": "sutuo",
    "title": "测试办法（2026 年修订）",
    "doc_no": "示例〔2026〕99号",
    "issuer": "测试学院",
    "effective_date": "2026-01-01",
    "doc_key": "test_policy",
    "version_label": "2026.1",
    "role": "policy",
}


def _compiled():
    return compile_markdown(SAMPLE_MD, dict(META))


# ---------------- 条款 ----------------

def test_clauses_are_extracted_and_unique():
    compiled = _compiled()
    keys = compiled.clause_keys()
    assert len(compiled.clauses) >= 5
    assert len(set(keys)) == len(keys)
    assert all(key.startswith("sutuo:示例〔2026〕99号:") for key in keys)
    assert [clause.order_index for clause in compiled.clauses] == sorted(
        clause.order_index for clause in compiled.clauses
    )


def test_article_no_and_heading_path():
    compiled = _compiled()
    first_article = next(clause for clause in compiled.clauses if clause.article_no)
    assert "测试办法" in first_article.heading_path
    assert first_article.article_no == "第一条"
    article_nos = {clause.article_no for clause in compiled.clauses}
    assert "第二至三条" in article_nos
    assert article_nos & {"第一条", "第三条"}


def test_clause_types_and_markdown_cleanup():
    compiled = _compiled()
    types = {clause.clause_type for clause in compiled.clauses}
    assert "item" in types
    assert "note" in types
    assert "faq" in types
    assert all("**" not in clause.text for clause in compiled.clauses)
    for clause in compiled.clauses:
        assert clause.text.strip()
        assert clause.tokens


def test_table_extracted_with_caption_and_rows():
    compiled = _compiled()
    assert len(compiled.tables) == 1
    table = compiled.tables[0]
    assert table.headers == ["级别", "奖项", "分值"]
    assert len(table.rows) == 2
    assert table.rows[0][2] == "7"
    assert "表 1" in table.caption
    assert table.table_id.endswith(":t1")


def test_validate_passes_for_complete_meta():
    report = validate_compiled(_compiled())
    assert report.ok
    assert report.can_publish
    assert not report.errors


def test_meta_warnings_and_publish_gate():
    meta = dict(META)
    meta["doc_no"] = ""
    meta["effective_date"] = None
    compiled = compile_markdown(SAMPLE_MD, meta)
    assert any(warning.startswith("[missing_doc_no]") for warning in compiled.warnings)
    report = validate_compiled(compiled)
    assert report.ok                      # 编译产物可用
    assert not report.can_publish         # 发布被拦住
    codes = {issue.code for issue in report.publish_blockers}
    assert {"missing_doc_no", "missing_effective_date"} <= codes


def test_empty_document_raises():
    with pytest.raises(PolicyParseError) as exc:
        compile_markdown("   \n\n", dict(META))
    assert exc.value.problems == ["empty_clause"]
    with pytest.raises(PolicyParseError):
        compile_markdown("# 只有标题\n", dict(META))


def test_missing_pack_raises():
    with pytest.raises(PolicyParseError):
        compile_markdown(SAMPLE_MD, {"title": "无 pack"})


def test_duplicate_clause_key_detected_by_validate():
    base = _compiled()
    duplicated = CompiledDocument(
        meta=base.meta,
        clauses=[base.clauses[0], base.clauses[0]],
        tables=[],
    )
    report = validate_compiled(duplicated)
    assert not report.ok
    assert any(issue.code == "duplicate_clause_key" for issue in report.errors)


# ---------------- 表格校验 ----------------

def test_table_header_mismatch_blocks_publish():
    markdown = SAMPLE_MD.replace(
        "| 省级 | 一等奖 | 5 |",
        "| 省级 | 一等奖 | 5 | 多出来一列 |",
    )
    compiled = compile_markdown(markdown, dict(META))
    assert any("table_header_mismatch" in warning for warning in compiled.warnings)
    report = validate_compiled(compiled)
    assert not report.ok
    assert any(issue.code == "table_header_mismatch" for issue in report.errors)


def test_non_numeric_score_blocks_publish():
    markdown = SAMPLE_MD.replace("| 国家级 | 一等奖 | 7 |", "| 国家级 | 一等奖 | 待定 |")
    compiled = compile_markdown(markdown, dict(META))
    report = validate_compiled(compiled)
    assert not report.ok
    assert any(issue.code == "score_not_numeric" for issue in report.errors)


def test_composite_score_column_not_false_positive():
    markdown = SAMPLE_MD.replace(
        "| 国家级 | 一等奖 | 7 |\n| 省级 | 一等奖 | 5 |",
        "| 国家级 | 一等奖 | 国家级 7/6/5 |\n| 省级 | 一等奖 | 省级 5/4/3 |",
    )
    compiled = compile_markdown(markdown, dict(META))
    report = validate_compiled(compiled)
    assert not any(issue.code == "score_not_numeric" for issue in report.issues)


def test_score_placeholder_allowed():
    markdown = SAMPLE_MD.replace("| 国家级 | 一等奖 | 7 |", "| 国家级 | 一等奖 | — |")
    compiled = compile_markdown(markdown, dict(META))
    report = validate_compiled(compiled)
    assert not any(issue.code == "score_not_numeric" for issue in report.errors)


# ---------------- 文件分发 ----------------

def test_compile_file_markdown_and_hash():
    data = SAMPLE_MD.encode("utf-8")
    compiled = compile_file("测试办法.md", data, dict(META))
    assert compiled.meta.source_hash == hashlib.sha256(data).hexdigest()
    assert compiled.meta.source_filename == "测试办法.md"
    assert "supersedes" not in {relation["relation_type"] for relation in compiled.relations}


def test_compile_file_carries_relations():
    meta = dict(META)
    meta["supersedes"] = "示例〔2016〕12 号"
    compiled = compile_file("测试办法.md", SAMPLE_MD.encode("utf-8"), meta)
    assert any(relation["relation_type"] == "supersedes" for relation in compiled.relations)


def test_compile_file_rejects_unsupported_extension():
    with pytest.raises(PolicyParseError) as exc:
        compile_file("坏文件.xlsx", b"abc", dict(META))
    assert ".xlsx" in str(exc.value)


def test_compile_file_rejects_empty_bytes():
    with pytest.raises(PolicyParseError):
        compile_file("空文件.md", b"", dict(META))


# ---------------- DOCX ----------------

def _docx_bytes() -> bytes:
    from docx import Document

    document = Document()
    document.add_heading("测试办法（2026 年修订）", level=1)
    document.add_heading("一、总则（第一条）", level=2)
    document.add_paragraph("第一条 为规范管理，制定本办法。")
    document.add_paragraph("同一作品只计最高分；不得重复计分。")
    table = document.add_table(rows=3, cols=2)
    table.cell(0, 0).text = "级别"
    table.cell(0, 1).text = "分值"
    table.cell(1, 0).text = "国家级"
    table.cell(1, 1).text = "7"
    table.cell(2, 0).text = "省级"
    table.cell(2, 1).text = "5"
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def test_compile_docx_paragraphs_and_table():
    compiled = compile_docx(_docx_bytes(), dict(META))
    assert len(compiled.clauses) >= 2
    assert "测试办法" in compiled.clauses[0].heading_path
    assert len(compiled.tables) == 1
    table = compiled.tables[0]
    assert table.headers == ["级别", "分值"]
    assert table.rows[0] == ["国家级", "7"]
    assert table.rows[1] == ["省级", "5"]
    assert table.page is None


def test_compile_docx_rejects_corrupt_file():
    with pytest.raises(PolicyParseError):
        compile_docx(b"not a docx", dict(META))


# ---------------- PDF ----------------

def _minimal_pdf(lines: list[str]) -> bytes:
    """手工拼一个只有一页、内置 Helvetica 的最小 PDF（避免引第三方生成库）。"""
    content = ["BT", "/F1 12 Tf", "72 720 Td"]
    for index, line in enumerate(lines):
        if index:
            content.append("0 -18 Td")
        escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        content.append("(" + escaped + ") Tj")
    content.append("ET")
    stream = "\n".join(content).encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += str(number).encode() + b" 0 obj\n" + body + b"\nendobj\n"
    xref_pos = len(out)
    out += b"xref\n0 " + str(len(objects) + 1).encode() + b"\n0000000000 65535 f \n"
    for offset in offsets[1:]:
        out += ("%010d 00000 n \n" % offset).encode()
    out += (
        b"trailer\n<< /Size " + str(len(objects) + 1).encode() + b" /Root 1 0 R >>\n"
        + b"startxref\n" + str(xref_pos).encode() + b"\n%%EOF\n"
    )
    return bytes(out)


def test_compile_pdf_extracts_text_and_pages():
    data = _minimal_pdf(["Article One: general provisions.", "Article Two: scoring rules.", "Article Three: review."])
    compiled = compile_pdf(data, dict(META))
    assert len(compiled.clauses) >= 2
    assert all(clause.page_from == 1 for clause in compiled.clauses)
    assert any("Article One" in clause.text for clause in compiled.clauses)


def test_compile_pdf_rejects_corrupt_file():
    with pytest.raises(PolicyParseError):
        compile_pdf(b"%PDF-1.4 garbage", dict(META))
