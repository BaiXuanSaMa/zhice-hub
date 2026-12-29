# -*- coding: utf-8 -*-
"""大模型封装：所有模型调用都从这里走。

没有 API Key 时返回 None，上层自动切到"规则 + 模板"的离线路径，
保证没有网络也能完整演示（这是答辩现场最常见的翻车点）。
调用失败不会抛异常，但会记录原因（last_error），供前端提示"已降级离线"。
"""
from __future__ import annotations

import json
import logging
import re
import time

from config.settings import (
    LLM_API_KEY,
    LLM_BASE_URL,
    LLM_MAX_RETRIES,
    LLM_RESERVE_FEN,
    LLM_MODEL,
    LLM_TEMPERATURE,
    LLM_TIMEOUT,
    llm_available,
)

log = logging.getLogger("campus_agent.llm")

_model = None
_last_error: str | None = None


def get_model():
    """惰性创建 LangChain 模型对象；不可用返回 None。"""
    global _model
    if not llm_available():
        return None
    if _model is None:
        from langchain_openai import ChatOpenAI

        _model = ChatOpenAI(
            model=LLM_MODEL,
            api_key=LLM_API_KEY,
            base_url=LLM_BASE_URL,
            temperature=LLM_TEMPERATURE,
            timeout=LLM_TIMEOUT,
            max_retries=LLM_MAX_RETRIES,
            max_tokens=1024,
        )
    return _model


def last_error() -> str | None:
    """最近一次调用失败的原因（成功时清空）。"""
    return _last_error


def chat(messages: list[dict], temperature: float | None = None) -> str | None:
    """调用一次模型；失败返回 None，由调用方兜底。"""
    global _last_error
    start = time.perf_counter()
    try:
        model = get_model()
        if model is None:
            _last_error = "当前仅启用本地规则和检索"
            return None
        from agent.budget import reserve
        if len(json.dumps(messages, ensure_ascii=False).encode("utf8")) > 24000 or not reserve(LLM_RESERVE_FEN):
            _last_error = "超过请求大小、频率或预算限制"
            return None
        if temperature is not None:
            model = model.bind(temperature=temperature)
        resp = model.invoke(messages)
        content = getattr(resp, "content", "")
        if isinstance(content, list):  # 少数兼容接口返回分段内容
            content = "".join(part.get("text", "") if isinstance(part, dict) else str(part) for part in content)
        _last_error = None
        return (content or "").strip() or None
    except Exception as exc:  # noqa: BLE001 - 网络/额度/鉴权任何异常都降级到离线
        _last_error = "模型服务暂不可用（" + type(exc).__name__ + "）"
        log.warning(
            "大模型调用失败，已降级离线（%.1fs）：%s", time.perf_counter() - start, _last_error
        )
        return None


_JSON_BLOCK = re.compile(r"\{.*\}", re.S)


def chat_json(messages: list[dict]) -> dict | None:
    """让模型输出 JSON，并容错解析（模型偶尔会包 ```json 代码块）。"""
    text = chat(messages)
    if not text:
        return None
    match = _JSON_BLOCK.search(text)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def probe() -> dict:
    """连通性自检：发一条极短消息，返回 {ok, model, elapsed, error}。"""
    start = time.perf_counter()
    text = chat([{"role": "user", "content": "ping，只回复两个字：在线"}])
    elapsed = time.perf_counter() - start
    return {
        "ok": bool(text),
        "model": LLM_MODEL,
        "elapsed": elapsed,
        "error": None if text else (_last_error or "模型没有返回内容"),
    }
