# -*- coding: utf-8 -*-
"""知识库文档加载：把 data/docs 下的 md / txt / pdf / docx 统一读成纯文本。"""
from __future__ import annotations

from pathlib import Path

from config.settings import DOCS_DIR

SUPPORTED = {".md", ".txt", ".pdf", ".docx"}


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


def _read_pdf(path: Path) -> str:
    import pdfplumber  # 延迟导入：没装依赖也能启动其它功能

    parts: list[str] = []
    with pdfplumber.open(str(path)) as pdf:
        for page in pdf.pages:
            parts.append(page.extract_text() or "")
    return "\n".join(parts)


def _read_docx(path: Path) -> str:
    from docx import Document

    doc = Document(str(path))
    return "\n".join(p.text for p in doc.paragraphs)


def load_documents(docs_dir: Path | None = None) -> list[dict]:
    """返回 [{"doc_id", "title", "text", "source", "file"}]。"""
    docs_dir = docs_dir or DOCS_DIR
    if not docs_dir.exists():
        return []

    documents: list[dict] = []
    for path in sorted(docs_dir.iterdir()):
        if not path.is_file() or path.suffix.lower() not in SUPPORTED:
            continue
        try:
            if path.suffix.lower() == ".pdf":
                text = _read_pdf(path)
            elif path.suffix.lower() == ".docx":
                text = _read_docx(path)
            else:
                text = _read_text(path)
        except Exception as exc:  # noqa: BLE001 - 单个文件损坏不应拖垮整个知识库
            documents.append({
                "doc_id": path.stem,
                "title": path.stem,
                "text": "",
                "source": path.name,
                "file": str(path),
                "error": f"读取失败：{exc}",
            })
            continue

        if not text.strip():
            documents.append({
                "doc_id": path.stem,
                "title": path.stem,
                "text": "",
                "source": path.name,
                "file": str(path),
                "error": "未提取到文字（可能是扫描件，需要 OCR）",
            })
            continue

        title = _guess_title(text) or path.stem
        documents.append({
            "doc_id": path.stem,
            "title": title,
            "text": text,
            "source": path.name,
            "file": str(path),
        })
    return documents


def _guess_title(text: str) -> str | None:
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("#"):
            return line.lstrip("#").strip()
        return line[:40]
    return None
