# -*- coding: utf-8 -*-
"""政策编译器（v2 契约 3.1）：把 MD / DOCX / PDF 编译成条款 + 表格。

产物是 CompiledDocument，供 PolicyStore 落库、diff 比较、retrieval 建索引。
解析重点不是"把字抠出来"，而是"把制度文本切成可引用的最小单元"：

1. 标题层级进 heading_path，条款号进 article_no，clause_key 稳定可回查；
2. 列表项 / 编号步骤 / 引用说明 / 常见问答分别打 clause_type；
3. 表格按行列还原，合并单元格做向下填充，表标题归到 caption；
4. PDF 记录页码，MD/DOCX 页码为 None；
5. 结构性问题（空条款、重复 key、表头列数不一致、分值非数字）写进
   warnings 或由 validate_compiled 给出阻断项，发布门禁在 store.publish 执行。

warnings 里带方括号前缀（如 [table_header_mismatch]）的条目会被
validate_compiled 识别为结构性阻断项，保证"编译可通过、发布被拦住"。
"""
from __future__ import annotations

import hashlib
import io
import re
from pathlib import Path
from typing import Any

from policy.models import (
    PARSER_VERSION,
    CompiledDocument,
    PolicyClause,
    PolicyDocumentMeta,
    PolicyParseError,
    PolicyTable,
    ValidationIssue,
    ValidationReport,
)

# ---------------- 正则 ----------------

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
_TABLE_ROW_RE = re.compile(r"^\s*\|")
_TABLE_SEP_CELL_RE = re.compile(r"^:?-{2,}:?$")
_ARTICLE_RE = re.compile(r"第([一二三四五六七八九十百零〇]+)(?:至([一二三四五六七八九十百零〇]+))?条")
_CHAPTER_RE = re.compile(r"^(?:附件\s*\d+|第[一二三四五六七八九十百]+[章节]|[一二三四五六七八九十]+、)")
_HEADING_STYLE_RE = re.compile(r"^(?:Heading|标题)\s*([1-6])$", re.IGNORECASE)
_BULLET_RE = re.compile(r"^(\s*)[-*+]\s+(.*)$")
_STEP_RE = re.compile(r"^(\s*)(\d+)[.、)]\s+(.*)$")
_NOTE_RE = re.compile(r"^(\s*)>\s?(.*)$")
_CAPTION_RE = re.compile(r"表\s*\d+")
_NUMBER_CELL_RE = re.compile(r"^-?\d+(?:\.\d+)?$")
_RANGE_CELL_RE = re.compile(r"^-?\d+(?:\.\d+)?\s*[~～至\-—]\s*-?\d+(?:\.\d+)?$")
_WORD_RE = re.compile(r"[a-zA-Z0-9_]+")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]+")

# 表头含这些词才可能是"分值列"；具体是否按数值校验还要看整列数字占比
_SCORE_HEADER_HINTS = ("分值", "分数", "学分", "点数", "points", "Points")
# 允许出现在分值列里的非数字占位
_SCORE_PLACEHOLDERS = ("", "-", "—", "/", "无", "不适用", "不计", "空缺", "合计", "总计", "小计")
# 表单类表格的收尾行（合计/签名）不是分值，不应判成"分值非数字"
_SCORE_FOOTER_RE = re.compile(r"^(?:合计|总计|小计|得分合计|专家签名|签名|评委签名|备注)")

# 分值列判定：非空单元格里 >=50% 能解析成数字/区间，才认为这一列是数值列。
# 这样 08_申报材料清单 里"分值"列写着"国家级 7/6/5/4/3"这类复合文本不会被误判；
# 而"7 / 待定"这种 2 行小表里有一个错值，仍能被识别为分值列并报错。
_NUMERIC_RATIO_MIN = 0.5
_NUMERIC_MIN_CELLS = 1


# ---------------- 基础工具 ----------------

def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data or b"").hexdigest()


def _decode_text(data: bytes, source: str = "") -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            text = (data or b"").decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
        if text.strip():
            return text
    text = (data or b"").decode("utf-8", errors="ignore")
    if not text.strip():
        raise PolicyParseError("文件内容为空或无法按 UTF-8/GB18030 解码", source=source)
    return text


def make_tokens(text: str) -> str:
    """把文本切成检索用 token 串：中文单字 + 二元组，英文/数字按词。

    policy_clauses.tokens 列存这个字符串；将来上 FTS5 时可直接用。
    """
    lowered = (text or "").lower()
    tokens = _WORD_RE.findall(lowered)
    for run in _CJK_RE.findall(lowered):
        tokens.extend(run)
        tokens.extend(run[i:i + 2] for i in range(len(run) - 1))
    return " ".join(tokens)


def _clean_inline(text: str) -> str:
    """去掉 Markdown 强调标记与换行，让条款文本可直接用于引用。"""
    value = str(text or "")
    value = re.sub(r"\*\*(.+?)\*\*", r"\1", value)
    value = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"\1", value)
    value = value.replace(chr(96), "")
    return " ".join(value.split())


def _normalize_cell(cell: Any) -> str:
    if cell is None:
        return ""
    return " ".join(str(cell).replace("\n", " ").split())


def _coerce_meta(meta: dict | PolicyDocumentMeta | None, *, source: str = "") -> PolicyDocumentMeta:
    if isinstance(meta, PolicyDocumentMeta):
        meta_obj = meta
    else:
        meta_obj = PolicyDocumentMeta.from_dict(meta or {})
    if not meta_obj.pack:
        raise PolicyParseError("meta.pack 缺失，无法确定政策包", source=source)
    return meta_obj


def _caption_for(prev_text: str, last_heading: str) -> str:
    if prev_text:
        plain = _clean_inline(prev_text)
        if _CAPTION_RE.search(plain) or plain.startswith("附件") or "（续）" in plain[:12] or "表 " in plain[:3]:
            return plain[:80]
    return last_heading


def _article_from_stack(stack: list[tuple[int, str]]) -> str:
    for _level, text in reversed(stack):
        match = _ARTICLE_RE.search(text or "")
        if match:
            return re.sub(r"\s+", "", match.group(0))
    return ""


def _clause_key(meta: PolicyDocumentMeta, article_no: str, order: int) -> str:
    base = f"{meta.pack}:{meta.key_part()}"
    if article_no:
        return f"{base}:{article_no}:{order}"
    return f"{base}:h{order}"


def _clause_type(kind: str, heading_path: str) -> str:
    if kind == "note":
        return "note"
    # 常见问答小节里的列表项优先归 faq，便于检索时区分"正文规则/问答解释"
    if "常见问题" in heading_path or "问答" in heading_path:
        return "faq"
    if kind == "step":
        return "step"
    if kind == "bullet":
        return "item"
    return "paragraph"


def _meta_warnings(meta: PolicyDocumentMeta) -> list[str]:
    warnings: list[str] = []
    if not meta.title:
        warnings.append("[missing_title] 文档标题为空")
    if not meta.doc_no:
        warnings.append("[missing_doc_no] 文档未提供文号（编译产物可用，发布会停下等补文号）")
    if not meta.effective_date:
        warnings.append("[missing_effective_date] 文档未提供生效日期（编译产物可用，发布会停下等补生效日）")
    return warnings


# ---------------- 表格 ----------------

def _is_separator_row(cells: list[str]) -> bool:
    if not cells:
        return False
    return all(_TABLE_SEP_CELL_RE.match(cell.strip() or "") for cell in cells)


def _split_md_row(line: str) -> list[str]:
    text = line.strip()
    if text.startswith("|"):
        text = text[1:]
    if text.endswith("|"):
        text = text[:-1]
    cells = re.split(r"(?<!\\)\|", text)
    return [_normalize_cell(cell.replace("\\|", "|")) for cell in cells]


def _table_warnings(headers: list[str], rows: list[list[str]], caption: str) -> list[str]:
    warnings: list[str] = []
    width = len(headers)
    if width <= 0:
        warnings.append("[table_header_mismatch] 表格没有表头：" + (caption or "未命名表"))
        return warnings
    for index, row in enumerate(rows, 1):
        if len(row) != width:
            warnings.append(
                "[table_header_mismatch] 表格「" + (caption or "未命名表") + "」表头 " + str(width)
                + " 列，第 " + str(index) + " 行列数 " + str(len(row))
            )
    return warnings


def _normalize_rows(headers: list[str], rows: list[list[str]]) -> list[list[str]]:
    width = len(headers)
    if width <= 0:
        return []
    fixed: list[list[str]] = []
    for row in rows:
        cells = list(row)
        if len(cells) > width:
            cells = cells[:width]
        if len(cells) < width:
            cells = cells + [""] * (width - len(cells))
        fixed.append(cells)
    return fixed


def _is_number_cell(cell: str) -> bool:
    value = _normalize_cell(cell)
    if value in _SCORE_PLACEHOLDERS:
        return True
    if _SCORE_FOOTER_RE.match(value):
        return True
    if _NUMBER_CELL_RE.match(value) or _RANGE_CELL_RE.match(value):
        return True
    # "10 分" / "5-8 分" 这类带单位的分值也算数字
    stripped = re.sub(r"\s*分$", "", value)
    return bool(_NUMBER_CELL_RE.match(stripped) or _RANGE_CELL_RE.match(stripped))


def _numeric_columns(table: PolicyTable) -> list[int]:
    columns: list[int] = []
    for index, header in enumerate(table.headers):
        if not any(hint in header for hint in _SCORE_HEADER_HINTS):
            continue
        cells = [row[index] for row in table.rows if index < len(row)]
        nonempty = [cell for cell in cells if _normalize_cell(cell)]
        if len(nonempty) < _NUMERIC_MIN_CELLS:
            continue
        numeric = sum(1 for cell in nonempty if _is_number_cell(cell))
        if numeric / len(nonempty) >= _NUMERIC_RATIO_MIN:
            columns.append(index)
    return columns


# ---------------- Markdown 解析 ----------------

def _markdown_blocks(text: str, page: int | None = None) -> list[dict]:
    lines = text.splitlines()
    blocks: list[dict] = []
    buffer: list[str] = []
    prev_text = ""
    last_heading = ""

    def flush() -> None:
        nonlocal buffer
        joined = "\n".join(part for part in buffer if part).strip()
        buffer = []
        if joined:
            blocks.append({"kind": "paragraph", "text": joined, "page": page})

    index = 0
    while index < len(lines):
        raw = lines[index]
        stripped = raw.strip()
        if not stripped:
            flush()
            index += 1
            continue

        heading = _HEADING_RE.match(stripped)
        if heading:
            flush()
            level = len(heading.group(1))
            title = _clean_inline(heading.group(2))
            blocks.append({"kind": "heading", "level": level, "text": title, "page": page})
            last_heading = title
            prev_text = title
            index += 1
            continue

        if _TABLE_ROW_RE.match(stripped):
            flush()
            table_lines: list[str] = []
            while index < len(lines) and _TABLE_ROW_RE.match(lines[index].strip()):
                table_lines.append(lines[index].strip())
                index += 1
            cells = [_split_md_row(line) for line in table_lines]
            if len(cells) >= 2 and _is_separator_row(cells[1]):
                headers, rows = cells[0], cells[2:]
            else:
                headers, rows = cells[0], cells[1:]
            caption = _caption_for(prev_text, last_heading)
            blocks.append({
                "kind": "table",
                "caption": caption,
                "headers": headers,
                "rows": _normalize_rows(headers, rows),
                "warnings": _table_warnings(headers, rows, caption),
                "page": page,
            })
            prev_text = caption or prev_text
            continue

        note = _NOTE_RE.match(stripped)
        if note:
            flush()
            blocks.append({"kind": "note", "text": _clean_inline(note.group(2)), "page": page})
            prev_text = note.group(2)
            index += 1
            continue

        bullet = _BULLET_RE.match(raw)
        if bullet:
            flush()
            blocks.append({"kind": "bullet", "text": _clean_inline(bullet.group(2)), "page": page})
            prev_text = bullet.group(2)
            index += 1
            continue

        step = _STEP_RE.match(stripped)
        if step:
            flush()
            blocks.append({"kind": "step", "text": _clean_inline(step.group(3)), "page": page})
            prev_text = step.group(3)
            index += 1
            continue

        buffer.append(stripped)
        prev_text = stripped
        index += 1

    flush()
    return blocks


# ---------------- DOCX 解析 ----------------

def _docx_table_rows(table: Any) -> list[list[str]]:
    """把 docx 表格转成二维文本：横向合并的重复单元格只保留一次，纵向合并保留值。"""
    rows: list[list[str]] = []
    for row in table.rows:
        cells: list[str] = []
        seen_tc: set[int] = set()
        for cell in row.cells:
            tc_id = id(cell._tc)
            if tc_id in seen_tc:
                cells.append("")
                continue
            seen_tc.add(tc_id)
            cells.append(_normalize_cell(cell.text))
        rows.append(cells)
    width = max((len(row) for row in rows), default=0)
    return [row + [""] * (width - len(row)) for row in rows]


def _docx_blocks(data: bytes) -> list[dict]:
    try:
        from docx import Document
        from docx.table import Table
        from docx.text.paragraph import Paragraph
    except ImportError as exc:  # pragma: no cover - 依赖缺失时给出人话错误
        raise PolicyParseError("编译 .docx 需要 python-docx（python-docx 未安装）") from exc

    try:
        document = Document(io.BytesIO(data))
    except Exception as exc:  # noqa: BLE001 - 损坏文件统一转成编译错误
        raise PolicyParseError("DOCX 解析失败：" + str(exc)) from exc

    blocks: list[dict] = []
    prev_text = ""
    last_heading = ""
    for child in document.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            paragraph = Paragraph(child, document)
            text = (paragraph.text or "").strip()
            if not text:
                continue
            style = ""
            try:
                style = paragraph.style.name if paragraph.style is not None else ""
            except Exception:  # noqa: BLE001 - 个别损坏样式表不影响正文
                style = ""
            heading = _HEADING_STYLE_RE.match(style or "")
            if heading:
                level = min(max(int(heading.group(1)), 1), 6)
                blocks.append({"kind": "heading", "level": level, "text": _clean_inline(text)})
                last_heading = _clean_inline(text)
            else:
                plain = _clean_inline(text)
                lowered = (style or "").lower()
                if "list" in lowered or "列表" in (style or ""):
                    blocks.append({"kind": "bullet", "text": plain})
                elif _STEP_RE.match(text):
                    blocks.append({"kind": "step", "text": plain})
                elif plain.startswith("注") or plain.startswith("说明"):
                    blocks.append({"kind": "note", "text": plain})
                else:
                    blocks.append({"kind": "paragraph", "text": plain})
            prev_text = text
        elif tag == "tbl":
            table = Table(child, document)
            rows = _docx_table_rows(table)
            if not rows:
                continue
            headers = rows[0]
            body = rows[1:]
            caption = _caption_for(prev_text, last_heading)
            blocks.append({
                "kind": "table",
                "caption": caption,
                "headers": headers,
                "rows": _normalize_rows(headers, body),
                "warnings": _table_warnings(headers, body, caption),
            })
    return blocks


# ---------------- PDF 解析 ----------------

def _fill_merged_cells(rows: list[list[Any]]) -> list[list[str]]:
    """pdfplumber 合并单元格常返回 None：只做**向下填充**（契约 3.1）。

    不从左边横向填充：横向填充会把"分值"列的数值复制进隔壁"证明材料"列，
    造成分值校验误报；纵向合并才是制度表格里最常见的合并形态。
    """
    grid = [[None if cell is None else _normalize_cell(cell) for cell in row] for row in rows]
    width = max((len(row) for row in grid), default=0)
    for row in grid:
        row.extend([None] * (width - len(row)))
    for r in range(len(grid)):
        for c in range(width):
            if grid[r][c]:
                continue
            grid[r][c] = grid[r - 1][c] if r > 0 and grid[r - 1][c] else ""
    return [[" ".join((cell or "").split()) for cell in row] for row in grid]


_PDF_CHAPTER_CAPTION_RE = re.compile(r"^(?:第[一二三四五六七八九十百]+章|附件\s*\d+|[一二三四五六七八九十]+、)")
_PDF_ARTICLE_LINE_RE = re.compile(r"^(第[一二三四五六七八九十百零〇]+条)")
_PDF_STEP_LINE_RE = re.compile(r"^(?:（[一二三四五六七八九十]+）|\d+\s*[.、]|[①②③④⑤⑥⑦⑧⑨⑩])")
_PDF_END_PUNCT = ("。", "！", "？", "；", "：", "!", "?", ";", ":", ".", "）", "】", "》")


def _pdf_heading_level(line: str) -> int | None:
    """识别 PDF 里真正的标题行。

    注意"第一条 根据……制定本办法。"这种整行是正文，不是标题——只有
    短行（条号独立成行或章/附件标题）才当 heading，否则正文会被丢掉。
    """
    # 条标题必须独立成行；"第一条 为贯彻落实……"这种整行是正文，交给段落解析
    if re.match(r"^第[一二三四五六七八九十百零〇]+条\s*$", line):
        return 3
    if re.match(r"^第[一二三四五六七八九十百]+章", line) and len(line) <= 40:
        return 1
    if re.match(r"^附件\s*\d", line) and len(line) <= 40:
        return 2
    if re.match(r"^[一二三四五六七八九十]+、", line) and len(line) <= 40:
        return 2
    return None


def _pdf_starts_new_block(line: str) -> bool:
    if _PDF_ARTICLE_LINE_RE.match(line):
        return True
    if _PDF_CHAPTER_CAPTION_RE.match(line) and line.endswith("："):
        return True
    if _PDF_STEP_LINE_RE.match(line):
        return True
    if line.startswith("注") or line.startswith("说明"):
        return True
    return False


def _join_wrapped(parts: list[str]) -> str:
    """把 PDF 折行拼回一句：中文直接相连，中英/数字之间补空格。"""
    text = ""
    for part in parts:
        if not text:
            text = part
            continue
        if re.search(r"[A-Za-z0-9]$", text) and re.match(r"^[A-Za-z0-9]", part):
            text += " " + part
        else:
            text += part
    return text


def _pdf_blocks(data: bytes) -> list[dict]:
    try:
        import pdfplumber
    except ImportError as exc:  # pragma: no cover
        raise PolicyParseError("编译 .pdf 需要 pdfplumber（未安装）") from exc

    blocks: list[dict] = []
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            for page_no, page in enumerate(pdf.pages, 1):
                try:
                    text = page.extract_text() or ""
                except Exception:  # noqa: BLE001 - 单页坏字体不应拖垮整份文件
                    text = ""
                lines = [raw.strip() for raw in text.splitlines() if raw.strip()]
                caption_lines = [
                    _clean_inline(line) for line in lines
                    if _CAPTION_RE.search(line) and len(line) <= 80
                ]

                buffer: list[str] = []

                def flush() -> None:
                    nonlocal buffer
                    if not buffer:
                        return
                    joined = _join_wrapped([_clean_inline(part) for part in buffer])
                    article = _PDF_ARTICLE_LINE_RE.match(joined)
                    blocks.append({
                        "kind": "paragraph",
                        "text": joined,
                        "page": page_no,
                        "article_no": re.sub(r"\s+", "", article.group(1)) if article else "",
                    })
                    buffer = []

                for line in lines:
                    level = _pdf_heading_level(line)
                    if level is not None:
                        flush()
                        blocks.append({
                            "kind": "heading", "level": level,
                            "text": _clean_inline(line), "page": page_no,
                        })
                        continue
                    if _pdf_starts_new_block(line):
                        flush()
                        buffer = [line]
                    else:
                        buffer.append(line)
                    if line.rstrip().endswith(_PDF_END_PUNCT):
                        flush()
                flush()

                try:
                    tables = page.extract_tables() or []
                except Exception:  # noqa: BLE001
                    tables = []
                for table_index, raw_table in enumerate(tables, 1):
                    rows = _fill_merged_cells(raw_table or [])
                    if not rows or not any(any(cell for cell in row) for row in rows):
                        continue
                    headers = rows[0]
                    body = rows[1:]
                    caption = caption_lines[-1] if caption_lines else f"第{page_no}页表格{table_index}"
                    blocks.append({
                        "kind": "table",
                        "caption": caption,
                        "headers": headers,
                        "rows": _normalize_rows(headers, body),
                        "warnings": _table_warnings(headers, body, caption),
                        "page": page_no,
                    })
    except PolicyParseError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise PolicyParseError("PDF 解析失败：" + str(exc)) from exc
    return blocks


# ---------------- 组装 ----------------

def _assemble(meta: PolicyDocumentMeta, blocks: list[dict]) -> CompiledDocument:
    clauses: list[PolicyClause] = []
    tables: list[PolicyTable] = []
    warnings: list[str] = []
    stack: list[tuple[int, str]] = []
    order = 0
    table_order = 0

    for block in blocks:
        kind = block.get("kind")
        if kind == "heading":
            level = int(block.get("level") or 1)
            title = _clean_inline(block.get("text") or "")
            while stack and stack[-1][0] >= level:
                stack.pop()
            if title:
                stack.append((level, title))
            continue
        if kind == "table":
            table_order += 1
            headers = list(block.get("headers") or [])
            table = PolicyTable(
                table_id=f"{meta.pack}:{meta.key_part()}:t{table_order}",
                caption=_clean_inline(block.get("caption") or ""),
                headers=[_normalize_cell(cell) for cell in headers],
                rows=_normalize_rows(headers, block.get("rows") or []),
                page=block.get("page"),
                order_index=table_order,
            )
            tables.append(table)
            warnings.extend(block.get("warnings") or [])
            continue

        text = _clean_inline(block.get("text") or "")
        if not text:
            continue
        order += 1
        heading_path = " › ".join(part for _level, part in stack if part)
        # PDF 里"第一条 正文..."整行是一段正文（不是标题），由 block 自带条号；
        # Markdown/DOCX 则由标题栈回溯条号。
        article_no = str(block.get("article_no") or "") or _article_from_stack(stack)
        page = block.get("page")
        clauses.append(
            PolicyClause(
                clause_key=_clause_key(meta, article_no, order),
                text=text,
                article_no=article_no,
                heading_path=heading_path,
                page_from=page,
                page_to=page,
                clause_type=_clause_type(kind, heading_path),
                order_index=order,
                tokens=make_tokens(text),
            )
        )

    if not clauses:
        raise PolicyParseError(
            "未提取到任何条款（空条款禁止入库）",
            source=meta.source_filename,
            problems=["empty_clause"],
        )
    if len({clause.clause_key for clause in clauses}) != len(clauses):
        raise PolicyParseError(
            "条款 clause_key 重复，无法保证引用可回查",
            source=meta.source_filename,
            problems=["duplicate_clause_key"],
        )
    if len({table.table_id for table in tables}) != len(tables):
        raise PolicyParseError(
            "表格 table_id 重复",
            source=meta.source_filename,
            problems=["duplicate_table_id"],
        )

    warnings.extend(_meta_warnings(meta))
    return CompiledDocument(meta=meta, clauses=clauses, tables=tables, relations=[], warnings=warnings)


# ---------------- 对外编译入口 ----------------

def compile_markdown(text: str, meta: dict | PolicyDocumentMeta) -> CompiledDocument:
    meta_obj = _coerce_meta(meta)
    if not (text or "").strip():
        raise PolicyParseError(
            "Markdown 文本为空", source=meta_obj.source_filename, problems=["empty_clause"],
        )
    return _assemble(meta_obj, _markdown_blocks(text))


def compile_docx(data: bytes, meta: dict | PolicyDocumentMeta) -> CompiledDocument:
    meta_obj = _coerce_meta(meta)
    if not data:
        raise PolicyParseError("DOCX 文件为空", source=meta_obj.source_filename)
    return _assemble(meta_obj, _docx_blocks(data))


def compile_pdf(data: bytes, meta: dict | PolicyDocumentMeta) -> CompiledDocument:
    meta_obj = _coerce_meta(meta)
    if not data:
        raise PolicyParseError("PDF 文件为空", source=meta_obj.source_filename)
    return _assemble(meta_obj, _pdf_blocks(data))


def compile_file(filename: str, data: bytes, meta: dict | PolicyDocumentMeta) -> CompiledDocument:
    """按扩展名分发编译；meta 可以是 dict，编译器会补 source_hash / 文件名。"""
    name = Path(str(filename or "")).name
    suffix = Path(name).suffix.lower()
    if isinstance(meta, PolicyDocumentMeta):
        meta_dict = meta.to_dict()
    else:
        meta_dict = dict(meta or {})
    meta_dict.setdefault("source_filename", name)
    if not meta_dict.get("source_hash"):
        meta_dict["source_hash"] = sha256_hex(data or b"")
    meta_dict.setdefault("parser_version", PARSER_VERSION)
    meta_obj = _coerce_meta(meta_dict, source=name)

    if suffix in (".md", ".markdown", ".txt"):
        compiled = compile_markdown(_decode_text(data, name), meta_obj)
    elif suffix == ".docx":
        compiled = compile_docx(data, meta_obj)
    elif suffix == ".pdf":
        compiled = compile_pdf(data, meta_obj)
    else:
        raise PolicyParseError("不支持的文件类型：" + (suffix or "（无扩展名）"), source=name)

    compiled.meta.source_filename = name
    compiled.meta.parser_version = meta_obj.parser_version or PARSER_VERSION
    relations = list(meta_dict.get("relations") or [])
    for key, relation_type in (("supersedes", "supersedes"), ("amends", "amends"), ("derived_from", "derived_from")):
        value = _normalize_cell(meta_dict.get(key))
        if value:
            relations.append({"relation_type": relation_type, "note": value})
    compiled.relations = relations
    return compiled


def compile_path(path: str | Path, meta: dict | PolicyDocumentMeta) -> CompiledDocument:
    source = Path(path)
    return compile_file(source.name, source.read_bytes(), meta)


# ---------------- 校验（发布门禁） ----------------

def validate_compiled(compiled: CompiledDocument) -> ValidationReport:
    """结构校验 + 发布门禁。

    severity=error 的问题让 check_policy 失败；warning 只提示，
    但 publish_blocking=True 的 warning（缺文号/生效日）仍会拦住发布。
    """
    issues: list[ValidationIssue] = []
    meta = compiled.meta

    if not meta.pack:
        issues.append(ValidationIssue("unknown_meta", "缺少 pack，无法归属政策包"))
    if not meta.title:
        issues.append(ValidationIssue(
            "missing_title", "缺少文档标题", severity="warning", publish_blocking=True,
        ))
    if not meta.doc_no:
        issues.append(ValidationIssue(
            "missing_doc_no", "缺少文号：正式发布前必须补齐（示例〔xxxx〕xx 号）",
            severity="warning", publish_blocking=True,
        ))
    if not meta.effective_date:
        issues.append(ValidationIssue(
            "missing_effective_date", "缺少生效日期：正式发布前必须补齐",
            severity="warning", publish_blocking=True,
        ))

    if not compiled.clauses:
        issues.append(ValidationIssue("empty_document", "文档没有任何条款"))
    seen: set[str] = set()
    for clause in compiled.clauses:
        if not (clause.text or "").strip():
            issues.append(ValidationIssue("empty_clause", "条款正文为空", clause_key=clause.clause_key))
        if not clause.clause_key:
            issues.append(ValidationIssue("empty_clause", "条款缺少 clause_key", clause_key=clause.clause_key))
        if clause.clause_key in seen:
            issues.append(ValidationIssue(
                "duplicate_clause_key", "条款 key 重复：" + clause.clause_key, clause_key=clause.clause_key,
            ))
        seen.add(clause.clause_key)

    table_ids: set[str] = set()
    for table in compiled.tables:
        if table.table_id in table_ids:
            issues.append(ValidationIssue(
                "duplicate_table_id", "表格 id 重复：" + table.table_id, table_id=table.table_id,
            ))
        table_ids.add(table.table_id)
        if not table.headers:
            issues.append(ValidationIssue(
                "table_empty", "表格没有表头：" + (table.caption or table.table_id),
                severity="warning", publish_blocking=False, table_id=table.table_id,
            ))
        elif not table.header_consistent():
            issues.append(ValidationIssue(
                "table_header_mismatch", "表头列数与数据行列数不一致：" + (table.caption or table.table_id),
                table_id=table.table_id,
            ))
        if not table.rows and table.headers:
            issues.append(ValidationIssue(
                "table_empty", "表格只有表头没有数据行：" + (table.caption or table.table_id),
                severity="warning", publish_blocking=False, table_id=table.table_id,
            ))
        for column in _numeric_columns(table):
            for row_index, row in enumerate(table.rows):
                if column >= len(row):
                    continue
                value = _normalize_cell(row[column])
                if value in _SCORE_PLACEHOLDERS:
                    continue
                if _is_number_cell(value):
                    continue
                issues.append(ValidationIssue(
                    "score_not_numeric",
                    "分值列出现非数字：" + (table.caption or table.table_id) + " 第 " + str(row_index + 1)
                    + " 行「" + value[:40] + "」",
                    table_id=table.table_id,
                ))

    # 编译阶段记录的结构性告警也要升级为阻断项
    for warning in compiled.warnings:
        if warning.startswith("[table_header_mismatch]"):
            issues.append(ValidationIssue(
                "table_header_mismatch", warning[len("[table_header_mismatch]"):].strip() or warning,
            ))
        elif warning.startswith("[duplicate_clause_key]"):
            issues.append(ValidationIssue("duplicate_clause_key", warning))
        elif warning.startswith("[duplicate_table_id]"):
            issues.append(ValidationIssue("duplicate_table_id", warning))

    return ValidationReport(issues=issues)
