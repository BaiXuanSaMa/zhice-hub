# -*- coding: utf-8 -*-
"""知识库检索工具：把 RAG 检索结果整理成"可引用"的上下文。

两条硬约定：
1. 所有"制度类问答"都要走这里，回答里必须带上 source/heading_path/clause，
   前端渲染成引用卡片，显著降低模型幻觉；
2. 算分类问题默认**不检索《新旧制度对照》**——那份文档把两版数字都复述一遍，
   先命中它就会把 2016 年的旧数字喂给模型（见 chunker 里的 doc_role）。

v2 切换（契约 3.3）：POLICY_KB_V2=on 时改调 policy.retrieval.search（条款级索引，
支持 pack/doc_role 过滤），返回结构保持旧格式 {found, hits, context, citations, reason}，
旧测试与旧调用方零改动；未开启时完全走原 rag 知识库。v2 抛异常时回退旧检索，
保证"检索升级"不会把对话拖垮。
"""
from __future__ import annotations

import os

from rag.knowledge_base import get_kb
from tools import sutuo_reference

# 低于这个分数认为"没检索到"，触发降级话术（分数是绝对融合分，不再是相对分）
MIN_HIT_SCORE = 0.20

# 默认排除的文档角色：新旧对照只在明确问"新旧差异"时才该被检索
DEFAULT_EXCLUDE_ROLES: tuple[str, ...] = ("diff",)

# 口语缩写补全：学生说"素拓"，制度原文写"素质拓展"，不补全会把检索带偏到别处
_EXPAND = {
    "素拓": "素质拓展",
    "大创": "大学生创新创业训练计划",
    "综测": "综合素质测评",
}


def _expand(query: str) -> str:
    extra = []
    for short, full in _EXPAND.items():
        if short in query and full not in query:
            extra.append(full)
    return query + (" " + " ".join(extra) if extra else "")


def policy_kb_enabled() -> bool:
    """是否切到 v2 政策库；默认关闭，保证旧行为可复现。"""
    return os.getenv("POLICY_KB_V2", "").strip().lower() in ("on", "1", "true", "yes")


def _legacy_search(query: str, top_k: int | None,
                   exclude_roles: tuple[str, ...] | None) -> list[dict]:
    return get_kb().search(_expand(query), top_k=top_k, exclude_roles=exclude_roles)


def _v2_search(query: str, top_k: int | None,
               exclude_roles: tuple[str, ...] | None) -> list[dict]:
    """policy.retrieval.search -> 旧 hits 结构（字段名对齐 rag/knowledge_base.py）。"""
    from policy.retrieval import search as policy_search

    hits = policy_search(
        _expand(query),
        top_k=top_k or 5,
        filters={"exclude_roles": list(exclude_roles or ())},
    )
    converted: list[dict] = []
    for hit in hits:
        converted.append({
            "chunk_id": hit.get("chunk_id", ""),
            "source": hit.get("source", ""),
            "title": hit.get("title", ""),
            "heading": hit.get("heading_path") or hit.get("heading") or "",
            "heading_path": hit.get("heading_path", ""),
            "clause": hit.get("clause", ""),
            "doc_role": hit.get("doc_role", "policy"),
            "item_hint": hit.get("item_hint") or [],
            "text": hit.get("text", ""),
            "parent_text": "",
            "snippet": hit.get("snippet", ""),
            "score": hit.get("score", 0.0),
        })
    return converted


def _render(hits: list[dict]) -> dict:
    """把 hits 渲染成 {found, hits, context, citations, reason}。"""
    context_parts = []
    for i, h in enumerate(hits, 1):
        head = f"[资料{i}] 来源：{h['source']}｜章节：{h.get('heading_path') or h.get('heading') or '正文'}"
        if h.get("clause"):
            head += f"｜条款：{h['clause']}"
        body = h["text"]
        # 小块（条款单元）单独读容易缺上下文，补一句所在小节的原文
        parent = (h.get("parent_text") or "").strip()
        if parent and len(body) < 160 and parent not in body:
            extra = parent[:300].replace("\n", " ")
            body = body + f"\n（同节上下文：{extra}）"
        context_parts.append(f"{head}\n{body}")

    citations = [
        {
            "source": h["source"],
            "heading": h.get("heading_path") or h.get("heading") or "正文",
            "clause": h.get("clause", ""),
            "score": h.get("score", 0),
            "snippet": h.get("snippet", ""),
        }
        for h in hits
    ]
    return {
        "found": True,
        "hits": hits,
        "context": "\n\n".join(context_parts),
        "citations": citations,
        "reason": "",
    }


def search(query: str, top_k: int | None = None,
           exclude_roles: tuple[str, ...] | None = DEFAULT_EXCLUDE_ROLES) -> dict:
    """检索知识库。

    返回：
      found     : 是否命中
      hits      : 原始片段列表（含 source/heading_path/clause/text/score）
      context   : 拼好的上下文，直接喂给大模型
      citations : 精简引用列表，用于前端展示
    """
    query = (query or "").strip()
    if not query:
        return {"found": False, "hits": [], "context": "", "citations": [], "reason": "查询为空"}

    hits: list[dict] | None = None
    fallback_reason = ""
    if policy_kb_enabled():
        try:
            hits = _v2_search(query, top_k, exclude_roles)
        except Exception as exc:  # noqa: BLE001 - v2 故障不能让制度问答整体失败
            hits = None
            fallback_reason = "（政策库 v2 不可用，已回退旧检索：" + type(exc).__name__ + "）"
    if hits is None:
        verified = sutuo_reference.lookup(query) if "policy" not in (exclude_roles or ()) else None
        hits = [verified] if verified else _legacy_search(query, top_k, exclude_roles)

    hits = [h for h in hits if h.get("score", 0) >= MIN_HIT_SCORE]
    if not hits:
        return {
            "found": False,
            "hits": [],
            "context": "",
            "citations": [],
            "reason": "知识库中没有找到足够相关的内容" + fallback_reason,
        }

    result = _render(hits)
    if fallback_reason:
        result["reason"] = fallback_reason
    return result
