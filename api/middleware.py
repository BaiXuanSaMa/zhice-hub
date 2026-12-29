# -*- coding: utf-8 -*-
"""HTTP 中间件：request_id、Metrics、CSRF、安全响应头（契约 §0 / CR-07/CR-08）。"""
from __future__ import annotations

import hmac
import time
import uuid

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse, Response

from api import config, metrics
from api.errors import error_body

_UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
_CSRF_EXEMPT_PATHS = {"/api/auth/login"}


class RequestContextMiddleware(BaseHTTPMiddleware):
    """生成/透传 X-Request-ID，并附加基础安全响应头。"""

    async def dispatch(self, request: Request, call_next) -> Response:
        incoming = (request.headers.get(config.request_id_header()) or "").strip()
        request_id = incoming[:128] or uuid.uuid4().hex
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers[config.request_id_header()] = request_id
        # 显式 charset：Windows PowerShell 5.1 / 旧客户端在缺少 charset 时会按本地编码
        # 解析 JSON，中文会乱码（离线验收脚本曾因此把 scope=全校 读成乱码）。
        content_type = response.headers.get("content-type", "")
        if content_type.startswith("application/json") and "charset" not in content_type:
            response.headers["content-type"] = content_type + "; charset=utf-8"
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        return response


class MetricsMiddleware(BaseHTTPMiddleware):
    """低基数 Prometheus 指标。"""

    async def dispatch(self, request: Request, call_next) -> Response:
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            label = metrics.route_label(request)
            metrics.observe(request.method, label, 500, time.perf_counter() - started)
            raise
        label = metrics.route_label(request)
        metrics.observe(request.method, label, response.status_code, time.perf_counter() - started)
        return response


def _audit_csrf_failure(request: Request) -> None:
    """最佳努力写审计（CR-06：所有 403 都写 audit_log；CSRF 阶段还没有 actor 身份）。

    ip 与 api.deps.client_ip 同口径：只取 TCP 对端地址。若这里采信
    X-Forwarded-For，攻击者就能把 CSRF 攻击的来源伪装成任意 IP，审计形同虚设。
    """
    try:
        from data_access import repository as repo

        ip = (request.client.host if request.client else "") or ""
        repo.write_audit(actor_id=None, action="csrf.deny", target=request.url.path,
                         detail={"method": request.method}, ip=ip[:64])
    except Exception:  # noqa: BLE001 - 审计失败不能改变 403 语义
        pass


class CsrfMiddleware(BaseHTTPMiddleware):
    """写请求 CSRF 双提交校验（登录豁免）。

    规则（契约 §5.1 + CR-08）：
    - 只在 `/api` 下的 POST/PUT/PATCH/DELETE 且**带会话 Cookie** 时校验——
      匿名请求本来就没有会话 Cookie，不存在 CSRF 风险（CR-08 允许匿名 chat）；
    - X-CSRF-Token 必须与 csrf_token Cookie 一致，否则 403 FORBIDDEN。
    """

    async def dispatch(self, request: Request, call_next) -> Response:
        path = request.url.path
        if (request.method in _UNSAFE_METHODS
                and path.startswith("/api")
                and path not in _CSRF_EXEMPT_PATHS
                and request.cookies.get(config.session_cookie_name())):
            cookie_token = request.cookies.get(config.csrf_cookie_name()) or ""
            header_token = request.headers.get("X-CSRF-Token") or ""
            if not cookie_token or not header_token or not hmac.compare_digest(cookie_token, header_token):
                request_id = getattr(request.state, "request_id", "")
                _audit_csrf_failure(request)
                return JSONResponse(
                    status_code=403,
                    content=error_body("FORBIDDEN", "CSRF 校验失败：请携带 X-CSRF-Token", request_id),
                )
        return await call_next(request)