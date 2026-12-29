# -*- coding: utf-8 -*-
"""知识库门面：加载文档 -> 切块 -> 建索引 -> 检索并返回可引用的片段。

检索策略是"关键词 + 语义 + 结构"三路融合：
- BM25 负责专有名词、条款编号（第六条、附件1）这类精确命中；
- 向量负责"学生换个说法问同一件事"（如"素拓分不够怎么办" vs "素质拓展学分未达标"）；
- 结构信号负责"问的是哪一类文档、哪一条条目"：
  * 算分类问题不该检索《新旧制度对照》，否则先喂一版 2016 年的旧数字；
  * 问句里出现了"读书笔记"，命中含该条目的块要加分。

配了 EMBED_API_KEY 才启用向量路，没配就纯 BM25 + 结构信号，两种模式对外接口一致。
"""
from __future__ import annotations

import threading

from config.settings import (
    DOCS_DIR,
    EMBED_WEIGHT,
    RETRIEVE_MIN_SCORE,
    RETRIEVE_TOP_K,
)
from rag import embedding
from rag.bm25 import BM25, tokenize
from rag.chunker import split_document
from rag.loader import load_documents

# 结构信号权重：BM25 主，标题与条目命中做修正
W_KEYWORD = 0.45
W_COVERAGE = 0.30
W_HEADING = 0.10
W_ITEM = 0.15

# 查询词在该块**正文**里的覆盖率下限：低于它直接判为"不相关"。
# 中文单字分词下，任何两句话都会共享几个字，"食堂几点开门"曾被打到 0.75 分，
# 所以闸门必须有；而且只看正文，不能看标题（"考核要点"里的"点"会放水）。
MIN_COVERAGE = 0.30


def _minmax(values: list[float]) -> list[float]:
    """把一路得分压到 0~1，避免 BM25 与余弦相似度量纲不同导致一边吃掉另一边。"""
    if not values:
        return []
    lo, hi = min(values), max(values)
    span = hi - lo
    if span <= 1e-9:
        return [1.0 if hi > 0 else 0.0 for v in values]
    return [(v - lo) / span for v in values]


class KnowledgeBase:
    def __init__(self) -> None:
        self.chunks: list[dict] = []
        self.documents: list[dict] = []
        self._index: BM25 | None = None
        self._tokens_full: list[set[str]] = []
        self._tokens_body: list[set[str]] = []
        self._vectors: list[list[float]] | None = None
        self._vector_error: str | None = None
        self._lock = threading.Lock()
        self._built = False

    # ---------- 构建 ----------

    def build(self, force: bool = False) -> dict:
        with self._lock:
            if self._built and not force:
                return self.stats()
            self.documents = load_documents(DOCS_DIR)
            self.chunks = []
            for doc in self.documents:
                if doc.get("error") or not doc.get("text"):
                    continue
                self.chunks.extend(split_document(doc))
            # 索引"标题 + 小节路径 + 正文"：文档标题里就写着"素质拓展学分实施办法"，
            # 只索引正文时，"素拓学分怎么认定"会被《选课规则摘要》里"学分怎么算"抢走。
            self._index = (
                BM25([self._index_text(c) for c in self.chunks]) if self.chunks else None
            )
            self._tokens_full = [set(tokenize(self._index_text(c))) for c in self.chunks]
            self._tokens_body = [set(tokenize(c.get("text", ""))) for c in self.chunks]
            self._build_vectors()
            self._built = True
            return self.stats()

    def _build_vectors(self) -> None:
        """为每个切块算向量；失败就静默降级，并在状态里留下原因。"""
        self._vectors = None
        self._vector_error = None
        if not self.chunks or not embedding.enabled():
            return
        texts = [c["text"] for c in self.chunks]
        vectors = embedding.embed_texts(texts)
        if vectors is None:
            self._vector_error = embedding.last_error() or "向量接口不可用"
            return
        self._vectors = vectors

    def _vector_scores(self, query: str) -> list[float] | None:
        if not self._vectors:
            return None
        q_vec = embedding.embed_texts([query])
        if not q_vec:
            return None
        return [embedding.cosine(q_vec[0], v) for v in self._vectors]

    # ---------- 检索 ----------

    @staticmethod
    def _index_text(chunk: dict) -> str:
        return " ".join([
            chunk.get("title", ""),
            chunk.get("heading_path", ""),
            chunk.get("text", ""),
        ])

    def search(self, query: str, top_k: int | None = None,
               min_score: float | None = None,
               exclude_roles: tuple[str, ...] | None = None,
               prefer_roles: tuple[str, ...] | None = None) -> list[dict]:
        if not self._built:
            self.build()
        if not self.chunks or not self._index:
            return []

        top_k = top_k or RETRIEVE_TOP_K
        raw = self._index.scores(query)
        if not raw:
            return []

        q_tokens = set(tokenize(query))
        item_hit = self._query_item(query)

        allowed = set(range(len(self.chunks)))
        if exclude_roles:
            allowed = {i for i in allowed
                       if self.chunks[i].get("doc_role") not in exclude_roles}
        if not allowed:
            return []

        keyword: list[float] = []
        heading_scores: list[float] = []
        item_scores: list[float] = []
        full_scores: list[float] = []
        covered: list[bool] = []
        q_count = len(q_tokens) or 1
        for idx, chunk in enumerate(self.chunks):
            score = raw[idx] if idx in allowed else 0.0
            keyword.append(score)

            head_tokens = set(tokenize(
                chunk.get("heading_path", "") + " " + chunk.get("heading", "")
            ))
            heading_scores.append(min(1.0, len(q_tokens & head_tokens) / q_count))

            item_scores.append(
                1.0 if item_hit and item_hit in (chunk.get("item_hint") or []) else 0.0
            )

            # 闸门只看正文：标题里"考核要点"的"点"会让"食堂几点开门"这类无关问题混进来
            body_cov = len(q_tokens & self._tokens_body[idx]) / q_count if q_tokens else 0.0
            covered.append(body_cov >= MIN_COVERAGE)

            full_cov = len(q_tokens & self._tokens_full[idx]) / q_count if q_tokens else 0.0
            full_scores.append(min(1.0, full_cov / 0.7))

        kw = _minmax(keyword)
        base = [
            W_KEYWORD * kw[i] + W_COVERAGE * full_scores[i]
            + W_HEADING * heading_scores[i] + W_ITEM * item_scores[i]
            if covered[i] else 0.0
            for i in range(len(kw))
        ]

        vector_raw = self._vector_scores(query)
        if vector_raw:
            vec = _minmax(vector_raw)
            weight = min(max(EMBED_WEIGHT, 0.0), 1.0)
            fused = [(1 - weight) * base[i] + weight * vec[i] for i in range(len(base))]
        else:
            fused = base

        ranked = sorted(range(len(fused)), key=lambda i: fused[i], reverse=True)[: max(top_k * 3, 12)]
        if not ranked:
            return []

        best = fused[ranked[0]]
        threshold = RETRIEVE_MIN_SCORE if min_score is None else min_score
        # 绝对阈值 + 相对阈值：既挡住"全是噪声"，也避免一条独大把同义的其它块挤掉
        floor = max(threshold, 0.45 * best)

        hits: list[dict] = []
        for idx in ranked:
            if idx not in allowed:
                continue
            score = fused[idx]
            if score < floor:
                continue
            chunk = self.chunks[idx]
            hits.append({
                "chunk_id": chunk["chunk_id"],
                "source": chunk["source"],
                "title": chunk["title"],
                "heading": chunk.get("heading", ""),
                "heading_path": chunk.get("heading_path", ""),
                "clause": chunk.get("clause", ""),
                "doc_role": chunk.get("doc_role", ""),
                "item_hint": chunk.get("item_hint") or [],
                "text": chunk["text"],
                "parent_text": chunk.get("parent_text", ""),
                "snippet": chunk["text"][:160].replace("\n", " "),
                "score": round(score, 3),
            })
            if len(hits) >= top_k:
                break
        return hits

    @staticmethod
    def _query_item(query: str) -> str:
        try:
            from tools import sutuo_matcher
        except Exception:  # noqa: BLE001
            return ""
        try:
            return sutuo_matcher.resolve_item(query).get("item_id", "")
        except Exception:  # noqa: BLE001
            return ""

    # ---------- 状态 ----------

    def stats(self) -> dict:
        roles: dict[str, int] = {}
        for chunk in self.chunks:
            role = chunk.get("doc_role", "policy")
            roles[role] = roles.get(role, 0) + 1
        return {
            "documents": len([d for d in self.documents if not d.get("error")]),
            "failed": len([d for d in self.documents if d.get("error")]),
            "chunks": len(self.chunks),
            "roles": roles,
            "sources": [d["source"] for d in self.documents if not d.get("error")],
            "errors": [f"{d['source']}：{d['error']}" for d in self.documents if d.get("error")],
            "vector": {
                "enabled": embedding.enabled(),
                "ready": bool(self._vectors),
                "model": embedding.EMBED_MODEL,
                "error": self._vector_error,
            },
        }


_KB: KnowledgeBase | None = None


def get_kb() -> KnowledgeBase:
    """进程内单例（Streamlit 里再叠一层缓存即可）。"""
    global _KB
    if _KB is None:
        _KB = KnowledgeBase()
        _KB.build()
    return _KB
