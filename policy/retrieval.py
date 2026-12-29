# -*- coding: utf-8 -*-
"""政策检索（v2 契约 3.3）：条款级 BM25 + 结构信号 + 重排 + 版本过滤。

索引来源是 data/policy/compiled 下脚本产出的编译产物（index.json + 文档 JSON）。
产物缺失时会在内存里按 data/policy/packs 清单即时编译一份，保证开发环境
不跑脚本也能检索；但生产/验收口径仍以 scripts/compile_policy.py 的产物为准。

为什么自己实现 BM25 而不复用 rag/knowledge_base：
1. 政策检索要按 pack / doc_role / 条款 key / 版本过滤，rag 的切块模型不提供这些维度；
2. 条款已经是"最小引用单元"，不需要再切块，直接对条款打分即可；
3. policy 包要保持可单测、零 DB、零网络依赖，不再引 rag 的全局单例。
"""
from __future__ import annotations

import functools
import json
import math
import os
import re
import threading
from collections import Counter
from pathlib import Path
from typing import Any

from policy.compiler import compile_file
from policy.models import CompiledDocument
from policy.packs import compiled_dir, iter_doc_specs, spec_meta, spec_available

# 检索默认参数；知识库切换（knowledge_tool）用 RETRIEVE_TOP_K 的口径
DEFAULT_TOP_K = 5
DEFAULT_MIN_SCORE = float(os.getenv("POLICY_RETRIEVE_MIN_SCORE", "0.18"))
MIN_BODY_COVERAGE = float(os.getenv("POLICY_MIN_BODY_COVERAGE", "0.30"))
RELATIVE_FLOOR = 0.45
W_KEYWORD = 0.50
W_COVERAGE = 0.32
W_HEADING = 0.10
W_ITEM = 0.08

_WORD_RE = re.compile(r"[a-zA-Z0-9_]+")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
_NUMBER_RE = re.compile(r"-?\d+(?:\.\d+)?")

# 发布/回滚后 +1，检索缓存失效（契约 3.2：POLICY_INDEX_VERSION +1）
POLICY_INDEX_VERSION = 0

_INDEX_LOCK = threading.Lock()
_INDEX: "PolicyIndex | None" = None
_INDEX_STAMP: tuple | None = None


def tokenize(text: str) -> list[str]:
    """中文单字 + 二元组，英文/数字按词；与 rag.bm25 口径一致，便于对照评测。"""
    lowered = (text or "").lower()
    tokens = _WORD_RE.findall(lowered)
    for run in _CJK_RE.findall(lowered):
        tokens.extend(run)
        tokens.extend(run[i:i + 2] for i in range(len(run) - 1))
    return tokens


@functools.lru_cache(maxsize=4096)
def _item_hints(text: str) -> tuple[str, ...]:
    """块里出现了哪些素拓条目（契约 3.3 item_hint）。

    复用 tools.sutuo_matcher 的别名表（同一份人工校对数据），
    检索问"读书笔记""志愿服务"时命中含该条目的条款可加分。
    """
    try:
        from tools import sutuo_matcher
    except Exception:  # noqa: BLE001 - 检索不应依赖 matcher 才能跑
        return ()
    alias_index = getattr(sutuo_matcher, "_ALIAS_INDEX", None) or {}
    low = text or ""
    found: list[str] = []
    for alias, item_id in alias_index.items():
        if alias and alias in low and item_id not in found:
            found.append(item_id)
    return tuple(found)


@functools.lru_cache(maxsize=1024)
def _query_item(query: str) -> str:
    try:
        from tools import sutuo_matcher
    except Exception:  # noqa: BLE001
        return ""
    try:
        return str(sutuo_matcher.resolve_item(query).get("item_id") or "")
    except Exception:  # noqa: BLE001
        return ""


def _minmax(values: list[float]) -> list[float]:
    if not values:
        return []
    low, high = min(values), max(values)
    span = high - low
    if span <= 1e-9:
        return [1.0 if high > 0 else 0.0 for _value in values]
    return [(value - low) / span for value in values]


class BM25:
    """纯 Python BM25（与 rag/bm25.py 同算法，policy 侧自包含）。"""

    def __init__(self, documents: list[str], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.counts = [Counter(tokenize(document)) for document in documents]
        self.sizes = [sum(counter.values()) for counter in self.counts]
        self.avgdl = (sum(self.sizes) / len(self.sizes)) if self.sizes else 0.0
        self.n = len(documents)
        document_freq: Counter = Counter()
        for counter in self.counts:
            document_freq.update(counter.keys())
        self.idf = {
            term: math.log(1 + (self.n - freq + 0.5) / (freq + 0.5))
            for term, freq in document_freq.items()
        }

    def scores(self, query: str) -> list[float]:
        if not self.n:
            return []
        query_tokens = tokenize(query)
        results = [0.0] * self.n
        for index, counter in enumerate(self.counts):
            doc_len = self.sizes[index] or 1
            score = 0.0
            for token in query_tokens:
                term_freq = counter.get(token, 0)
                if not term_freq:
                    continue
                idf = self.idf.get(token, 0.0)
                score += idf * (term_freq * (self.k1 + 1)) / (
                    term_freq + self.k1 * (1 - self.b + self.b * doc_len / (self.avgdl or 1))
                )
            results[index] = score
        return results


def _artifact_paths(root: Path) -> tuple[Path, list[dict]]:
    index_file = root / "index.json"
    if not index_file.is_file():
        return index_file, []
    try:
        raw = json.loads(index_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return index_file, []
    documents = [row for row in (raw.get("documents") or []) if isinstance(row, dict)]
    return index_file, documents


def _load_compiled_documents() -> tuple[list[dict], str, str]:
    """返回 (文档列表, 数据来源, 生成时间)。优先读编译产物，缺失时即时编译。"""
    root = compiled_dir()
    index_file, documents = _artifact_paths(root)
    if documents:
        loaded: list[dict] = []
        for row in documents:
            artifact = root / str(row.get("artifact") or "")
            if not artifact.is_file():
                continue
            try:
                payload = json.loads(artifact.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            compiled = CompiledDocument.from_dict(payload).to_dict()
            compiled["pack"] = row.get("pack") or compiled["meta"].get("pack", "")
            compiled["doc_key"] = row.get("doc_key") or compiled["meta"].get("doc_key", "")
            compiled["artifact"] = str(artifact)
            compiled["compiled_at"] = str(payload.get("compiled_at") or "")
            loaded.append(compiled)
        if loaded:
            return loaded, "compiled", str(documents[0].get("compiled_at") or "")
    return _compile_specs_in_memory(), "memory", ""


def _compile_specs_in_memory() -> list[dict]:
    documents: list[dict] = []
    for spec in iter_doc_specs():
        if not spec_available(spec):
            continue
        path = Path(spec["source_path"])
        try:
            compiled = compile_file(path.name, path.read_bytes(), spec_meta(spec))
        except Exception:  # noqa: BLE001 - 单个文件编译失败不应让检索整体挂掉
            continue
        payload = compiled.to_dict()
        payload["pack"] = spec["pack"]
        payload["doc_key"] = spec["doc_key"]
        payload["artifact"] = ""
        payload["compiled_at"] = ""
        documents.append(payload)
    return documents


def _chunks_from_document(document: dict) -> list[dict]:
    meta = document.get("meta") or {}
    pack = document.get("pack") or meta.get("pack") or ""
    doc_key = document.get("doc_key") or meta.get("doc_key") or ""
    source = meta.get("source_filename") or ""
    title = meta.get("title") or ""
    doc_role = meta.get("role") or "policy"
    version_id = int(document.get("version_id") or 0)
    chunks: list[dict] = []
    for clause in document.get("clauses") or []:
        text = str(clause.get("text") or "").strip()
        if not text:
            continue
        heading_path = str(clause.get("heading_path") or "")
        clause_no = str(clause.get("article_no") or "")
        chunks.append({
            "chunk_id": str(clause.get("clause_key") or ""),
            "clause_key": str(clause.get("clause_key") or ""),
            "source": source,
            "title": title,
            "heading": heading_path.split(" › ")[-1] if heading_path else title,
            "heading_path": heading_path,
            "clause": clause_no,
            "text": text,
            "snippet": text[:160],
            "doc_role": doc_role,
            "item_hint": list(_item_hints(text)),
            "page": clause.get("page_from"),
            "version_id": version_id,
            "pack": pack,
            "doc_key": doc_key,
            "clause_type": str(clause.get("clause_type") or "paragraph"),
            "table_id": "",
            "is_table": False,
        })
    for table in document.get("tables") or []:
        headers = [str(cell) for cell in (table.get("headers") or [])]
        caption = str(table.get("caption") or "")
        table_id = str(table.get("table_id") or "")
        for row_index, row in enumerate(table.get("rows") or [], 1):
            cells = [str(cell) for cell in row]
            text = " ".join(part for part in [caption, " | ".join(headers), " | ".join(cells)] if part)
            if not text.strip():
                continue
            chunks.append({
                "chunk_id": table_id + "#r" + str(row_index),
                "clause_key": table_id + "#r" + str(row_index),
                "source": source,
                "title": title,
                "heading": caption or title,
                "heading_path": caption or title,
                "clause": caption,
                "text": text,
                "snippet": text[:160],
                "doc_role": doc_role,
                "item_hint": list(_item_hints(text)),
                "page": table.get("page"),
                "version_id": version_id,
                "pack": pack,
                "doc_key": doc_key,
                "clause_type": "table_row",
                "table_id": table_id,
                "is_table": True,
            })
    return chunks


_ARTICLE_QUERY_RE = re.compile(r"^第([一二三四五六七八九十百零〇]+)(?:至([一二三四五六七八九十百零〇]+))?条$")


def _article_matches(query: str, article_no: str) -> bool:
    """条款号容错匹配：查"第九条"也要能命中标题里的"第九至十条"。"""
    query = (query or "").strip()
    article_no = (article_no or "").strip()
    if not query:
        return True
    if query in article_no:
        return True
    match = _ARTICLE_QUERY_RE.match(query)
    if not match:
        return False
    start = match.group(1)
    end = match.group(2) or start
    return start in article_no or end in article_no


class PolicyIndex:
    """内存索引：文档 -> 条款/表格行 chunk + BM25。"""

    def __init__(self, documents: list[dict], source: str = "compiled"):
        self.documents = documents
        self.source = source
        self.index_version = POLICY_INDEX_VERSION
        self.chunks: list[dict] = []
        for document in documents:
            self.chunks.extend(_chunks_from_document(document))
        self._bm25 = BM25([
            " ".join([chunk.get("title", ""), chunk.get("heading_path", ""), chunk.get("text", "")])
            for chunk in self.chunks
        ]) if self.chunks else None
        self._body_tokens = [set(tokenize(chunk.get("text", ""))) for chunk in self.chunks]
        self._all_tokens = [
            set(tokenize(" ".join([chunk.get("title", ""), chunk.get("heading_path", ""), chunk.get("text", "")])))
            for chunk in self.chunks
        ]

    # ---------- 过滤 ----------

    @staticmethod
    def _allowed(chunk: dict, filters: dict | None) -> bool:
        filters = filters or {}
        pack = filters.get("pack")
        if pack and chunk.get("pack") not in (pack if isinstance(pack, (list, tuple, set)) else [pack]):
            return False
        role = filters.get("doc_role") or filters.get("role")
        if role and chunk.get("doc_role") not in (role if isinstance(role, (list, tuple, set)) else [role]):
            return False
        exclude_roles = filters.get("exclude_roles") or ()
        if exclude_roles and chunk.get("doc_role") in exclude_roles:
            return False
        doc_key = filters.get("doc_key")
        if doc_key and chunk.get("doc_key") != doc_key:
            return False
        version = filters.get("version_id")
        if version not in (None, "") and int(chunk.get("version_id") or 0) != int(version):
            return False
        clause_types = filters.get("clause_types")
        if clause_types and chunk.get("clause_type") not in clause_types:
            return False
        tables = filters.get("tables")
        if tables is False and chunk.get("is_table"):
            return False
        if tables is True and not chunk.get("is_table"):
            return False
        article = filters.get("article_no")
        if article and not _article_matches(str(article), str(chunk.get("clause") or "")):
            return False
        return True

    # ---------- 检索 ----------

    def search(self, query: str, top_k: int = DEFAULT_TOP_K, filters: dict | None = None,
               min_score: float | None = None) -> list[dict]:
        query = (query or "").strip()
        if not query or not self.chunks or self._bm25 is None:
            return []
        raw = self._bm25.scores(query)
        query_tokens = set(tokenize(query))
        if not query_tokens:
            return []
        allowed = [index for index, chunk in enumerate(self.chunks) if self._allowed(chunk, filters)]
        if not allowed:
            return []

        keyword: list[float] = []
        full_cov: list[float] = []
        body_cov: list[float] = []
        heading_cov: list[float] = []
        item_scores: list[float] = []
        query_item = _query_item(query)
        for index, chunk in enumerate(self.chunks):
            keyword.append(raw[index] if index in allowed else 0.0)
            all_tokens = self._all_tokens[index]
            full_cov.append(min(1.0, len(query_tokens & all_tokens) / (len(query_tokens) or 1) / 0.7))
            body_cov.append(len(query_tokens & self._body_tokens[index]) / (len(query_tokens) or 1))
            heading_tokens = set(tokenize(chunk.get("heading_path", "") + " " + chunk.get("heading", "")))
            heading_cov.append(len(query_tokens & heading_tokens) / (len(query_tokens) or 1))
            item_scores.append(
                1.0 if query_item and query_item in (chunk.get("item_hint") or []) else 0.0
            )

        normalized = _minmax(keyword)
        scores: list[tuple[int, float]] = []
        for index in allowed:
            if body_cov[index] < MIN_BODY_COVERAGE:
                continue
            score = (
                W_KEYWORD * normalized[index]
                + W_COVERAGE * full_cov[index]
                + W_HEADING * min(1.0, heading_cov[index])
                + W_ITEM * item_scores[index]
            )
            if score <= 0:
                continue
            scores.append((index, score))
        if not scores:
            return []

        scores.sort(key=lambda item: item[1], reverse=True)
        best = scores[0][1]
        threshold = DEFAULT_MIN_SCORE if min_score is None else min_score
        floor = max(threshold, RELATIVE_FLOOR * best)
        hits: list[dict] = []
        for index, score in scores:
            if score < floor:
                continue
            hits.append(self._hit(self.chunks[index], round(score, 3)))
            if len(hits) >= top_k:
                break
        return hits

    @staticmethod
    def _hit(chunk: dict, score: float) -> dict:
        return {
            "chunk_id": chunk["chunk_id"],
            "clause_key": chunk["clause_key"],
            "source": chunk["source"],
            "title": chunk["title"],
            "heading": chunk["heading"],
            "heading_path": chunk["heading_path"],
            "clause": chunk["clause"],
            "text": chunk["text"],
            "snippet": chunk["snippet"],
            "score": score,
            "doc_role": chunk["doc_role"],
            "item_hint": list(chunk.get("item_hint") or []),
            "page": chunk.get("page"),
            "version_id": chunk.get("version_id", 0),
            "pack": chunk.get("pack", ""),
            "doc_key": chunk.get("doc_key", ""),
            "clause_type": chunk.get("clause_type", "paragraph"),
            "table_id": chunk.get("table_id", ""),
            "is_table": bool(chunk.get("is_table")),
        }

    # ---------- 条款定位（工作指引解析 clause_refs 用） ----------

    def find_clauses(self, pack: str | None = None, contains: str | None = None,
                     article: str | None = None, heading_contains: str | None = None,
                     limit: int = 3) -> list[dict]:
        found: list[dict] = []
        needle = (contains or "").strip()
        heading_needle = (heading_contains or "").strip()
        for chunk in self.chunks:
            if chunk.get("is_table"):
                continue
            if pack and chunk.get("pack") != pack:
                continue
            if needle and needle not in chunk.get("text", ""):
                continue
            if article and not _article_matches(article, str(chunk.get("clause") or "")):
                continue
            if heading_needle and heading_needle not in (chunk.get("heading_path") or ""):
                continue
            found.append(self._hit(chunk, 1.0))
            if len(found) >= limit:
                break
        return found

    def stats(self) -> dict:
        packs: dict[str, int] = {}
        roles: dict[str, int] = {}
        for chunk in self.chunks:
            packs[chunk.get("pack", "")] = packs.get(chunk.get("pack", ""), 0) + 1
            roles[chunk.get("doc_role", "")] = roles.get(chunk.get("doc_role", ""), 0) + 1
        return {
            "documents": len(self.documents),
            "chunks": len(self.chunks),
            "tables": sum(1 for chunk in self.chunks if chunk.get("is_table")),
            "packs": packs,
            "roles": roles,
            "source": self.source,
            "index_version": self.index_version,
        }


def _stamp() -> tuple:
    root = compiled_dir()
    files = [root / "index.json"]
    if root.exists():
        files.extend(sorted(path for path in root.rglob("*.json") if path.name != "index.json"))
    parts = [POLICY_INDEX_VERSION]
    for path in files:
        try:
            parts.append((str(path), path.stat().st_mtime_ns, path.stat().st_size))
        except OSError:
            parts.append((str(path), 0, 0))
    return tuple(parts)


def get_index(force: bool = False) -> PolicyIndex:
    global _INDEX, _INDEX_STAMP
    stamp = _stamp()
    with _INDEX_LOCK:
        if _INDEX is not None and not force and _INDEX_STAMP == stamp and _INDEX.index_version == POLICY_INDEX_VERSION:
            return _INDEX
        documents, source, _generated = _load_compiled_documents()
        _INDEX = PolicyIndex(documents, source=source)
        _INDEX_STAMP = stamp
        return _INDEX


def rebuild_index() -> PolicyIndex:
    return get_index(force=True)


def bump_index_version() -> int:
    """发布/回滚后调用：版本号 +1，强制下次检索重建索引。"""
    global POLICY_INDEX_VERSION, _INDEX
    with _INDEX_LOCK:
        POLICY_INDEX_VERSION += 1
        _INDEX = None
    return POLICY_INDEX_VERSION


def index_version() -> int:
    return POLICY_INDEX_VERSION


def index_stats() -> dict:
    return get_index().stats()


def search(query: str, top_k: int = DEFAULT_TOP_K, filters: dict | None = None) -> list[dict]:
    """条款级检索，返回契约 3.3 的 Hit 列表。"""
    return get_index().search(query, top_k=top_k, filters=filters)


def index_of_documents(documents: list[dict]) -> PolicyIndex:
    """用给定文档快照建临时索引（CR-04：API 按 version=published/archived 检索用）。

    API 层从 PolicyStore 取某个版本的 compiled_dict 列表（字段同编译产物），
    交给这里即可按版本检索，不需要数据库与文件索引保持同步。
    """
    return PolicyIndex([dict(document) for document in (documents or [])], source="version")


def search_documents(documents: list[dict], query: str, top_k: int = DEFAULT_TOP_K,
                     filters: dict | None = None) -> list[dict]:
    """按给定版本快照检索；用法见 index_of_documents。"""
    return index_of_documents(documents).search(query, top_k=top_k, filters=filters)


def rerank(query: str, hits: list[dict], top_n: int = 5) -> list[dict]:
    """规则重排：优先"短语精确命中 + 条款号命中 + 标题命中"，再保留原分。

    设计成确定性规则而不是模型打分：离线可用、可解释、可回归；
    将来接向量/模型重排时只需替换本函数，接口不变。
    """
    query = (query or "").strip()
    if not hits:
        return []
    query_tokens = set(tokenize(query))
    query_numbers = set(_NUMBER_RE.findall(query))
    ranked: list[dict] = []
    for rank, hit in enumerate(hits):
        text = str(hit.get("text") or "")
        heading = str(hit.get("heading_path") or hit.get("heading") or "")
        chunk_tokens = set(tokenize(text + " " + heading))
        overlap = len(query_tokens & chunk_tokens) / (len(query_tokens) or 1)
        phrase = 1.0 if query and query in text else 0.0
        numbers = set(_NUMBER_RE.findall(text))
        number_bonus = 1.0 if query_numbers and query_numbers & numbers else 0.0
        article = str(hit.get("clause") or "")
        article_bonus = 1.0 if article and any(number in article for number in query_numbers) else 0.0
        base = float(hit.get("score") or 0.0)
        score = 0.45 * overlap + 0.20 * phrase + 0.10 * number_bonus + 0.05 * article_bonus + 0.20 * base
        ranked.append({**hit, "rerank_score": round(score, 4), "original_rank": rank + 1})
    ranked.sort(key=lambda item: item["rerank_score"], reverse=True)
    return ranked[:top_n]
