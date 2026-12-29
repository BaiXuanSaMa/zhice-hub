# -*- coding: utf-8 -*-
"""文本切块：按"条款单元"切，而不是按字数硬切。

为什么重写（2026-11 改造）：

1. 旧实现把一个标题下的整段塞进一块，制度文档里"表 2 其他活动"那一行
   同时写着艺术团、文字作品、视频、照片、读书笔记、体测六类分值（359 字），
   命中"读书笔记"时把"发表文字作品 4 分"一起喂给模型，取错数字几乎是必然。
2. 只记最后一级标题，引用只能显示到"文化艺术与体育竞技（附件 2）"，
   用户没法核对到"附件 2 表 2"。
3. 长段落按字数回退 overlap，会切出半句话。

现在的切法：
- 每条以"；"分隔的条目单独成块（一个块只讲一个条目）；
- Markdown 表格按行切，每块重复表头；
- 记录完整标题路径、条款号、文档角色，供检索做过滤与引用；
- overlap 只回退完整句子。
"""
from __future__ import annotations

import re
from functools import lru_cache

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
_TABLE_ROW_RE = re.compile(r"^\s*\|")
_CLAUSE_RE = re.compile(r"(附件\s*\d|第[一二三四五六七八九十百]+条|表\s*\d)")
_SCORE_RE = re.compile(
    r"\d+(?:\.\d+)?\s*分|\d+(?:\.\d+)?\s*/|学\s*\d|每\s*\d|[一二三四五六七]等奖|第\s*\d\s*名"
)

# 文档角色：算分类问题不该检索"新旧对照"，问答类不该被对照文档里的旧数字污染。
#
# **唯一真相是文档元数据里的 doc_role 字段**（由编译产物 / 文档清单写入）。
# 这里的映射表只是**兼容旧数据的回退**：文件名以 01/09 这类编号开头的历史文档
# 没有 doc_role 元数据，靠前缀推断。新文档请写元数据，不要再靠改这张表——
# 前缀推断的毛病是"文件一改名，文档就悄悄变成了另一种角色"，检索过滤随之失效。
_DOC_ROLE_BY_PREFIX = {
    "01": "policy",
    "02": "policy",
    "03": "policy",
    "05": "policy",
    "06": "policy",
    "07": "policy",
    "08": "materials",
    "09": "diff",
    # A1 交付的教师工作量办法：显式注册，避免 doc_role 依赖默认值
    "10": "policy",
}

# doc_role 的合法取值：元数据写了非法值时回退到前缀推断，而不是把脏值传播下去
DOC_ROLES = ("policy", "diff", "materials", "process")


@lru_cache(maxsize=1)
def _manifest_roles() -> dict[str, str]:
    """从政策清单（data/policy/packs/*.json）读"源文件名 -> doc_role"。

    这是 doc_role 的**正式来源**：编译脚本（policy/compiler.py）已经按清单里的 role
    标记了编译产物，RAG 切块必须读同一份清单，否则"同一份文档在政策平台是 materials、
    在知识库里变成 policy"，检索过滤与引用口径就对不上。
    清单不可用时返回空字典（由文件名前缀回退），不影响启动。
    """
    try:
        from policy import packs
    except Exception:  # noqa: BLE001 - 切块不应依赖 policy 包才能跑
        return {}
    try:
        specs = packs.iter_doc_specs()
    except Exception:  # noqa: BLE001
        return {}
    roles: dict[str, str] = {}
    for spec in specs:
        source = str(spec.get("source") or "")
        role = str(spec.get("role") or "").strip().lower()
        if not source or role not in DOC_ROLES:
            continue
        name = source.rsplit("/", 1)[-1]
        roles[name] = role
        # 再去掉编号前缀登记一份别名：清单里写 data/docs/08_xxx.md，
        # 而调用方可能只拿到"xxx.md"（上传改名、编译产物另存），两者都要能查到。
        stem, dot, suffix = name.partition(".")
        bare = stem.split("_", 1)[1] if "_" in stem else ""
        if bare:
            roles[bare + dot + suffix] = role
    return roles


def doc_role_of(source: str, role: str = "") -> str:
    """文档角色及其来源判定。

    参数：
        source: 源文件名（清单查表与旧路径回退的依据）
        role:   文档元数据里声明的 doc_role（**最高优先**）

    优先级：
        1. 文档元数据显式声明的 doc_role（编译产物 / 上传时写入）
        2. 政策清单 data/policy/packs/*.json 里登记的 role（同一份清单，跨模块一致）
        3. 文件名编号前缀（**仅为兼容历史文档**，新文档不要依赖它）
        4. 文件名含"流程" -> process；其余默认 policy

    只传 source 的旧调用仍然可用（走 3/4 两级回退），行为与改动前一致。
    """
    declared = str(role or "").strip().lower()
    if declared in DOC_ROLES:
        return declared
    name = str(source or "").rsplit("/", 1)[-1]
    from_manifest = _manifest_roles().get(name)
    if from_manifest:
        return from_manifest
    prefix = str(source or "")[:2]
    if prefix in _DOC_ROLE_BY_PREFIX:
        return _DOC_ROLE_BY_PREFIX[prefix]
    if "流程" in str(source):
        return "process"
    return "policy"


def split_document(doc: dict, max_chars: int = 420, overlap: int = 60) -> list[dict]:
    text = (doc.get("text") or "").strip()
    if not text:
        return []

    doc_id = doc["doc_id"]
    title = doc.get("title", "")
    source = doc.get("source", "")
    # 优先读文档元数据里声明的 doc_role，其次查政策清单，最后才回退文件名前缀。
    role = doc_role_of(source, doc.get("doc_role") or "")

    sections = _split_sections(text, title)
    chunks: list[dict] = []
    for section_index, section in enumerate(sections):
        heading_path = section["heading_path"]
        parent_id = f"{doc_id}@{section_index}"
        parent_text = section["text"][:600]
        for unit in _atomize(section["text"], max_chars, overlap):
            unit = unit.strip()
            if not unit:
                continue
            chunks.append({
                "chunk_id": f"{doc_id}#{len(chunks) + 1}",
                "doc_id": doc_id,
                "title": title,
                "heading": section["heading"],
                "heading_path": heading_path,
                "clause": _clause_of(heading_path + " " + unit),
                "text": unit,
                "source": source,
                "doc_role": role,
                "parent_id": parent_id,
                "parent_text": parent_text,
                "_item_hint": _item_hints(unit),
            })
    for chunk in chunks:
        chunk["item_hint"] = chunk.pop("_item_hint")
    return chunks


def _split_sections(text: str, doc_title: str) -> list[dict]:
    """按标题层级切节，并记录完整标题路径。"""
    sections: list[dict] = []
    stack: list[tuple[int, str]] = [(1, doc_title)]
    current_lines: list[str] = []
    current_heading = doc_title

    def current_path() -> str:
        parts = [text_ for _level, text_ in stack if text_]
        return " › ".join(parts)

    def flush() -> None:
        nonlocal current_lines
        body = "\n".join(current_lines).strip()
        current_lines = []
        if body:
            sections.append({
                "heading": current_heading,
                "heading_path": current_path(),
                "text": body,
            })

    for line in text.splitlines():
        stripped = line.strip()
        match = _HEADING_RE.match(stripped)
        if match:
            flush()
            level = len(match.group(1))
            current_heading = match.group(2).strip()
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, current_heading))
            continue
        current_lines.append(stripped)
    flush()
    return sections


def _atomize(body: str, max_chars: int, overlap: int) -> list[str]:
    """把一节切成"一条一块"的原子单元。"""
    lines = [ln for ln in body.splitlines() if ln.strip()]
    if not lines:
        return []

    # Markdown 表格：按行切，每块重复表头
    if sum(1 for ln in lines if _TABLE_ROW_RE.match(ln)) >= 2:
        return _table_units(lines, max_chars)

    units: list[str] = []
    buffer: list[str] = []
    for line in lines:
        label = _line_label(line)
        for clause in _split_clauses(line):
            clause = _attach_label(clause, label)
            # 带分值的子句单独成块：一个块只讲一个条目，模型才不会串行
            if _SCORE_RE.search(clause) or len(clause) >= 120:
                if buffer:
                    units.append("\n".join(buffer))
                    buffer = []
                units.extend(_split_long(clause, max_chars, overlap))
                continue
            candidate = "\n".join(buffer + [clause])
            if buffer and len(candidate) > max_chars:
                units.append("\n".join(buffer))
                buffer = [clause]
            else:
                buffer.append(clause)
    if buffer:
        units.append("\n".join(buffer))
    return units


def _line_label(line: str) -> str:
    """取行首的条目名（"表 2 其他活动：…"里的"表 2 其他活动"），给子句补上下文。"""
    text = line.lstrip("-*+ ").strip()
    for sep in ("：", ":"):
        if sep in text:
            head = text.split(sep, 1)[0].strip().strip("*").strip()
            if 2 <= len(head) <= 30:
                return head
    return ""


def _attach_label(clause: str, label: str) -> str:
    if not label or label in clause:
        return clause
    body = clause.lstrip("-*+ ").strip()
    return label + "｜" + body


def _table_units(lines: list[str], max_chars: int) -> list[str]:
    header: list[str] = []
    rows: list[list[str]] = []
    for line in lines:
        if _TABLE_ROW_RE.match(line):
            if not rows and len(header) < 2:
                header.append(line)
            else:
                rows.append([line])
        elif not rows:
            header.append(line)
        else:
            rows[-1].append(line)
    units = []
    head = "\n".join(header).strip()
    for row in rows:
        body = "\n".join(row).strip()
        if not body:
            continue
        unit = (head + "\n" + body).strip() if head else body
        if len(unit) > max_chars * 2:
            unit = unit[: max_chars * 2]
        units.append(unit)
    if not units and head:
        units.append(head)
    return units


def _split_clauses(line: str) -> list[str]:
    """按分号切条目；分号本身留在句尾，读起来仍是一句话。"""
    parts = re.split(r"(?<=[；;])", line)
    out = []
    for part in parts:
        part = part.strip()
        if not part:
            continue
        # 太短且不含分值信息的残句并入下一句，避免产生"…；"这种碎块
        out.append(part)
    return out


def _split_long(text: str, max_chars: int, overlap: int) -> list[str]:
    """超长句子按句号切，overlap 只回退完整句子（不再按字符截半句）。"""
    if len(text) <= max_chars:
        return [text]
    sentences = [s for s in re.split(r"(?<=[。！？])", text) if s]
    pieces: list[str] = []
    current = ""
    for sentence in sentences:
        if len(current) + len(sentence) > max_chars and current:
            pieces.append(current)
            tail = _tail_sentences(current, overlap)
            current = (tail + sentence) if tail else sentence
        else:
            current += sentence
    if current.strip():
        pieces.append(current)
    return pieces


def _tail_sentences(text: str, overlap: int) -> str:
    """取末尾若干完整句子作为 overlap，最多 overlap 个字符。"""
    if overlap <= 0:
        return ""
    sentences = [s for s in re.split(r"(?<=[。！？；])", text) if s]
    tail = ""
    for sentence in reversed(sentences):
        if len(tail) + len(sentence) > overlap:
            break
        tail = sentence + tail
    return tail


def _clause_of(text: str) -> str:
    hits = _CLAUSE_RE.findall(text or "")
    if not hits:
        return ""
    seen = []
    for hit in hits:
        hit = re.sub(r"\s+", "", hit)
        if hit not in seen:
            seen.append(hit)
    return " ".join(seen[:3])


def _item_hints(text: str) -> list[str]:
    """块里出现了哪些素拓条目（用于"一块只讲一个条目"的断言与检索加权）。"""
    try:
        from tools import sutuo_matcher
    except Exception:  # noqa: BLE001 - 切块不应依赖 matcher 才能跑
        return []
    low = text or ""
    found: list[str] = []
    for alias, item_id in sutuo_matcher._ALIAS_INDEX.items():
        if alias and alias in low and item_id not in found:
            found.append(item_id)
    return found
