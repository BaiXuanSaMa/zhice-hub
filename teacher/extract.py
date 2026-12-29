# -*- coding: utf-8 -*-
"""多文件解析：把教师上传的 PDF / Word / PPT / Excel / 文本统一抽成纯文本。

为什么不用第三方解析库统一包：校园场景里老师传的文件很杂，
不同格式各有稳定的读法，这里按扩展名分别处理，任一文件失败都不影响其他文件，
返回结构里保留每份文件的状态与错误原因，界面可以逐条显示"哪份没读出来、为什么"。
"""
from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

MAX_CHARS_PER_FILE = 200_000
SUPPORTED = {".pdf", ".docx", ".pptx", ".xlsx", ".txt", ".md", ".csv"}

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"[ \t\u3000]+")
_BLANK_RE = re.compile(r"\n{3,}")


def _clean(text: str) -> str:
    text = _TAG_RE.sub(" ", text or "")
    text = text.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    text = text.replace("&quot;", '"').replace("&apos;", "'")
    lines = [_WS_RE.sub(" ", ln).strip() for ln in text.splitlines()]
    return _BLANK_RE.sub("\n\n", "\n".join(ln for ln in lines if ln))[:MAX_CHARS_PER_FILE]


def _read_pdf(data: bytes) -> str:
    import pdfplumber

    parts = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for page in pdf.pages:
            parts.append(page.extract_text() or "")
    return "\n\n".join(parts)


def _read_docx(data: bytes) -> str:
    import docx

    document = docx.Document(io.BytesIO(data))
    parts = [p.text for p in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells]
            if any(cells):
                parts.append(" | ".join(cells))
    return "\n".join(parts)


def _read_pptx(data: bytes) -> str:
    """按 ppt/slides/slideN.xml 逐页取 <a:t> 文本，不引入额外依赖。"""
    parts = []
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        names = [n for n in zf.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)]
        names.sort(key=lambda n: int(re.search(r"(\d+)", n.rsplit("/", 1)[-1]).group(1)))
        for idx, name in enumerate(names, 1):
            xml = zf.read(name).decode("utf-8", errors="ignore")
            texts = re.findall(r"<a:t>(.*?)</a:t>", xml, flags=re.S)
            if texts:
                parts.append(f"[第 {idx} 页]\n" + "\n".join(_clean(t) for t in texts if t.strip()))
    return "\n\n".join(parts)


def _read_xlsx(data: bytes) -> str:
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    parts = []
    for ws in wb.worksheets:
        rows = []
        for row in ws.iter_rows(values_only=True):
            cells = [str(c).strip() for c in row if c is not None and str(c).strip()]
            if cells:
                rows.append(" | ".join(cells))
        if rows:
            parts.append(f"[工作表：{ws.title}]\n" + "\n".join(rows))
    wb.close()
    return "\n\n".join(parts)


def _read_text(data: bytes) -> str:
    for enc in ("utf-8", "utf-8-sig", "gbk", "gb18030"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="ignore")


_READERS = {
    ".pdf": _read_pdf,
    ".docx": _read_docx,
    ".pptx": _read_pptx,
    ".xlsx": _read_xlsx,
    ".txt": _read_text,
    ".md": _read_text,
    ".csv": _read_text,
}


def extract_one(filename: str, data: bytes) -> dict:
    """解析单个文件，返回 {name, ext, ok, text, chars, error}。"""
    name = Path(filename).name
    ext = Path(filename).suffix.lower()
    base = {"name": name, "ext": ext, "chars": 0, "text": "", "error": "", "ok": False}
    if ext not in SUPPORTED:
        return {**base, "error": f"不支持的格式 {ext or '(无扩展名)'}，支持 PDF / Word / PPT / Excel / 文本"}
    reader = _READERS.get(ext)
    if reader is None:
        return {**base, "error": f"暂不支持解析 {ext}"}
    try:
        text = _clean(reader(data))
    except Exception as exc:  # noqa: BLE001 - 单个文件失败不能影响整批
        return {**base, "error": f"解析失败：{type(exc).__name__}: {exc}"[:200]}
    if not text.strip():
        return {**base, "error": "未提取到文字（可能是扫描件或纯图片，需要 OCR）"}
    return {**base, "ok": True, "text": text, "chars": len(text)}


def extract_many(files: list[tuple[str, bytes]]) -> list[dict]:
    return [extract_one(name, data) for name, data in files]