# -*- coding: utf-8 -*-
"""向量化封装：把文本批量转成向量，供知识库做混合检索。

设计要点：
1. **可选能力**：没配 EMBED_API_KEY 时一律返回 None，检索自动回落到 BM25，
   保证无网络、无 Key 的机器上照样能完整演示。
2. **本地缓存**：按"模型 + 文本内容"做哈希缓存到 .rag_cache/embeddings.json，
   重建索引时只为新增/改动的切块付费，避免每次都全量调接口。
3. **不抛异常**：接口失败只记原因（last_error），由调用方决定是否降级，
   不能让检索把整轮对话一起拖垮。
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import time
from pathlib import Path

import requests

from config.settings import (
    BASE_DIR,
    EMBED_API_KEY,
    EMBED_BASE_URL,
    EMBED_DIM,
    EMBED_MODEL,
    EMBED_SEND_DIMENSIONS,
    EMBED_TIMEOUT,
    embedding_available,
)

log = logging.getLogger("campus_agent.embedding")

CACHE_DIR = BASE_DIR / ".rag_cache"
CACHE_FILE = CACHE_DIR / "embeddings.json"
BATCH_SIZE = 32          # 单次请求的文本条数（接口上限 64，留余量）
MAX_CHARS_PER_TEXT = 2000  # 单条文本截断长度，防止超长切块触发 400

_last_error: str | None = None
_cache: dict[str, dict[str, list[float]]] | None = None
_cache_dirty = False


def last_error() -> str | None:
    return _last_error


def enabled() -> bool:
    """向量检索是否真的可用（有 Key + 有地址 + 开关未强制离线）。"""
    return embedding_available()


# ---------------- 缓存 ----------------

def _load_cache() -> dict[str, dict[str, list[float]]]:
    global _cache
    if _cache is None:
        try:
            _cache = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            _cache = {}
    return _cache


def _save_cache() -> None:
    global _cache_dirty
    if not _cache_dirty or _cache is None:
        return
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        CACHE_FILE.write_text(
            json.dumps(_cache, ensure_ascii=False), encoding="utf-8"
        )
        _cache_dirty = False
    except OSError as exc:  # 缓存写不进去不影响检索，只是下次要重新算
        log.warning("向量缓存写入失败：%s", exc)


def _key(text: str) -> str:
    raw = f"{EMBED_MODEL}\x00{text}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


# ---------------- 接口调用 ----------------

def _call_api(batch: list[str]) -> list[list[float]] | None:
    """调用一次向量接口，失败返回 None 并记录原因。"""
    global _last_error
    url = f"{EMBED_BASE_URL.rstrip('/')}/embeddings"
    payload = {"model": EMBED_MODEL, "input": [t[:MAX_CHARS_PER_TEXT] for t in batch]}
    # CR-03：显式声明维度，保证与 pgvector 列 POLICY_CLAUSES.EMBEDDING 一致；
    # 服务端不认 dimensions 时该字段会被忽略，返回维度仍由下面的一致性校验兜底。
    if EMBED_SEND_DIMENSIONS:
        payload["dimensions"] = EMBED_DIM
    headers = {
        "Authorization": f"Bearer {EMBED_API_KEY}",
        "Content-Type": "application/json",
    }
    start = time.perf_counter()
    try:
        resp = requests.post(url, json=payload, headers=headers, timeout=EMBED_TIMEOUT)
        if resp.status_code != 200:
            _last_error = f"HTTP {resp.status_code}: {resp.text[:200]}"
            log.warning("向量接口返回异常：%s", _last_error)
            return None
        data = resp.json().get("data") or []
        # 接口不保证按输入顺序返回，用 index 排序后再还原
        ordered = sorted(data, key=lambda item: item.get("index", 0))
        vectors = [item.get("embedding") or [] for item in ordered]
        if len(vectors) != len(batch) or any(not v for v in vectors):
            _last_error = f"返回条数不匹配（请求 {len(batch)}，返回 {len(vectors)}）"
            return None
        # CR-03：向量维度必须与 EMBED_DIM 一致，否则写入 pgvector 列会失败；
        # 不一致时记录原因并返回 None，检索自动降级为 BM25。
        if EMBED_DIM:
            dims = sorted({len(vector) for vector in vectors})
            if dims != [EMBED_DIM]:
                _last_error = f"向量维度不一致：返回 {dims}，EMBED_DIM={EMBED_DIM}"
                log.warning("向量接口维度异常：%s", _last_error)
                return None
        _last_error = None
        log.debug("向量接口 %d 条，用时 %.2fs", len(batch), time.perf_counter() - start)
        return vectors
    except requests.RequestException as exc:
        _last_error = f"{type(exc).__name__}: {exc}"[:300]
        log.warning("向量接口调用失败：%s", _last_error)
        return None


def embed_texts(texts: list[str]) -> list[list[float]] | None:
    """批量取向量：先查缓存，缺的才走接口；有任何一批失败就整体返回 None。"""
    if not enabled() or not texts:
        return None

    cache = _load_cache()
    by_model = cache.setdefault(EMBED_MODEL, {})
    keys = [_key(t) for t in texts]

    missing: list[int] = []
    for i, k in enumerate(keys):
        if k not in by_model:
            missing.append(i)

    if missing:
        for start in range(0, len(missing), BATCH_SIZE):
            chunk = missing[start:start + BATCH_SIZE]
            vectors = _call_api([texts[i] for i in chunk])
            if vectors is None:
                return None
            for i, vec in zip(chunk, vectors):
                by_model[keys[i]] = vec
                global _cache_dirty
                _cache_dirty = True
        _save_cache()

    return [by_model[k] for k in keys]


def stats() -> dict:
    cache = _load_cache()
    return {
        "enabled": enabled(),
        "model": EMBED_MODEL,
        "dim": EMBED_DIM,
        "send_dimensions": EMBED_SEND_DIMENSIONS,
        "base_url": EMBED_BASE_URL if enabled() else "",
        "cached": sum(len(v) for v in cache.values()),
        "last_error": _last_error,
    }


def clear_cache() -> int:
    """清空向量缓存（换模型或换文档口径后调用）。"""
    global _cache, _cache_dirty
    removed = stats()["cached"]
    _cache = {}
    _cache_dirty = True
    _save_cache()
    return removed


# ---------------- 相似度 ----------------

def cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if not na or not nb:
        return 0.0
    return dot / (na * nb)


def cache_path() -> Path:
    return CACHE_FILE
