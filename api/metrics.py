# -*- coding: utf-8 -*-
"""Prometheus 指标（契约 §5.2：/metrics）。

只暴露低基数指标：method / 路由模板 / 状态码；不记录 query 与用户身份。
"""
from __future__ import annotations

import time

from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from starlette.requests import Request

REQUESTS_TOTAL = Counter(
    "campus_api_requests_total", "API 请求数", ["method", "path", "status"]
)
REQUEST_DURATION = Histogram(
    "campus_api_request_duration_seconds", "API 请求耗时", ["method", "path"],
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0),
)
CHAT_REQUESTS = Counter(
    "campus_api_chat_requests_total", "对话请求数", ["mode", "role", "result"]
)
SSE_STREAMS = Counter(
    "campus_api_sse_streams_total", "SSE 流数量", ["result"]
)


def route_label(request: Request) -> str:
    """路由模板（避免路径参数造成标签爆炸）。"""
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    if path:
        return str(path)
    segments = [part for part in request.url.path.split("/") if part]
    if segments and segments[0] == "api":
        return "/api/" + (segments[1] if len(segments) > 1 else "")
    return "/" + (segments[0] if segments else "")


def observe(method: str, label: str, status: int, duration: float) -> None:
    REQUESTS_TOTAL.labels(method=method, path=label, status=str(status)).inc()
    REQUEST_DURATION.labels(method=method, path=label).observe(duration)


def timer() -> float:
    return time.perf_counter()


def payload() -> tuple[bytes, str]:
    return generate_latest(), CONTENT_TYPE_LATEST
