# -*- coding: utf-8 -*-
"""SSE 编码 + 15s 心跳 + error 终止（契约 §10 CR-07）。

设计：
- 服务层 B2（agent.service.ask_stream）是同步生成器；这里用工作线程 + asyncio.Queue 桥接，
  主协程 15s 收不到事件就发 SSE 注释 `: ping`，客户端断开时停止消费（不让线程卡死进程）。
- 事件名白名单：meta / trace / token / citations / verify / done / error；
  error 与 done 都是终止事件（error 之后绝不发 done）。
- meta / error 的 data 一定带 request_id（缺失时由 API 注入）。
- 事件源固定为 B2 的 agent.service.ask_stream（不再保留 ask 合成 fallback，避免掩盖接口问题）。
"""
from __future__ import annotations

import asyncio
import inspect
import json
import logging
import threading
from typing import Any, AsyncIterator, Callable, Iterator

from api import config

log = logging.getLogger("campus_api.sse")

ALLOWED_EVENTS = ("meta", "trace", "token", "citations", "verify", "done", "error")
TERMINAL_EVENTS = ("done", "error")

SSE_HEADERS = {
    "Cache-Control": "no-cache, no-transform",
    "X-Accel-Buffering": "no",
    "Connection": "keep-alive",
}


def format_event(event: str, data: Any) -> str:
    """SSE 帧：`event: <name>\ndata: <json>\n\n`。"""
    payload = data if isinstance(data, dict) else {"value": data}
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def ping_frame() -> str:
    return ": ping\n\n"


def _load_service():
    from agent import service  # 延迟导入：auth 等端点不依赖 agent 初始化
    return service


def _filter_kwargs(fn: Callable, kwargs: dict) -> dict:
    """只传目标函数接受的关键字（兼容 B2 落地前后的签名差异）。"""
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return dict(kwargs)
    params = sig.parameters.values()
    if any(param.kind == param.VAR_KEYWORD for param in params):
        return dict(kwargs)
    allowed = {
        name for name, param in sig.parameters.items()
        if param.kind in (param.POSITIONAL_OR_KEYWORD, param.KEYWORD_ONLY)
    }
    return {key: value for key, value in kwargs.items() if key in allowed}


def call_ask(kwargs: dict) -> dict:
    """非流式调用 service.ask（B2 签名对齐；失败向上抛）。"""
    service = _load_service()
    fn = getattr(service, "ask", None)
    if not callable(fn):
        raise RuntimeError("agent.service.ask 不可用")
    result = fn(**_filter_kwargs(fn, kwargs))
    return dict(result or {})


def service_events(kwargs: dict, request_id: str, session_id: str | None) -> Iterator[dict]:
    """事件源：B2 的 service.ask_stream（事件契约见 §10 CR-07）。

    B2 已交付 ask_stream，这里不再保留「用 ask 合成事件」的 fallback，避免签名不匹配时
    静默降级；生成器异常会由 sse_stream 统一转成 error 事件并终止。
    """
    service = _load_service()
    fn = getattr(service, "ask_stream", None)
    if not callable(fn):
        raise RuntimeError("agent.service.ask_stream 不可用（B2 接口缺失）")
    yield from fn(**_filter_kwargs(fn, kwargs))


def format_service_event(event: Any, request_id: str) -> tuple[str | None, str]:
    """把服务层事件转成 (SSE 文本, 事件名)。无法识别返回 (None, "")。"""
    name = ""
    data: Any = None
    if isinstance(event, dict):
        name = str(event.get("event") or event.get("type") or "").strip().lower()
        data = event.get("data", event.get("payload"))
    elif isinstance(event, str):
        name, data = "token", {"text": event}
    if not name:
        return None, ""
    if name in ("ping", "heartbeat"):
        return ping_frame(), "ping"
    if name not in ALLOWED_EVENTS:
        text = format_event("trace", {"node": name, "detail": json.dumps(data, ensure_ascii=False)[:500]})
        return text, "trace"
    payload = data if isinstance(data, dict) else {"value": data}
    if name in ("meta", "error"):
        payload.setdefault("request_id", request_id)
        if not payload.get("request_id"):
            payload["request_id"] = request_id
    if name == "done":
        payload.setdefault("answer", "")
        payload.setdefault("tool_result", {})
        payload.setdefault("suggested", [])
        payload.setdefault("used_llm", False)
        payload.setdefault("reflect", {})
    return format_event(name, payload), name


async def sse_stream(
    event_source: Callable[[], Iterator[dict]],
    request_id: str,
) -> AsyncIterator[str]:
    """同步事件源 → SSE 异步生成器（含心跳、error/done 终止、断开清理）。"""
    queue: asyncio.Queue = asyncio.Queue()
    loop = asyncio.get_running_loop()
    stop = threading.Event()

    def put(event) -> None:
        try:
            loop.call_soon_threadsafe(queue.put_nowait, event)
        except RuntimeError:  # 客户端已断开 / 事件循环已关闭
            stop.set()

    def worker() -> None:
        try:
            for event in event_source():
                if stop.is_set():
                    break
                put(event)
        except Exception as exc:  # noqa: BLE001 - 统一转 error 事件
            log.exception("SSE 事件源异常")
            put({"event": "error", "data": {"code": "INTERNAL", "message": str(exc) or "服务内部错误"}})
        finally:
            put(None)

    thread = threading.Thread(target=worker, daemon=True, name="campus-sse")
    thread.start()
    terminated = False
    try:
        while not terminated:
            try:
                event = await asyncio.wait_for(queue.get(), timeout=config.sse_ping_seconds())
            except asyncio.TimeoutError:
                yield ping_frame()
                continue
            if event is None:
                break
            text, name = format_service_event(event, request_id)
            if text is not None:
                yield text
            if name in TERMINAL_EVENTS:
                terminated = True
    finally:
        stop.set()