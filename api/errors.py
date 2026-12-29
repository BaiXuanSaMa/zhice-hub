# -*- coding: utf-8 -*-
"""统一错误信封与异常处理（契约 §0 / §10 N-06）。

错误响应固定为：
    {"error": {"code": "AUTH_REQUIRED", "message": "请先登录", "request_id": "..."}}
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger("campus_api.errors")

# HTTP 状态 → 契约错误码（N-06）
STATUS_TO_CODE: dict[int, str] = {
    400: "VALIDATION_ERROR",
    401: "AUTH_REQUIRED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "FORBIDDEN",
    409: "CONFLICT",
    413: "VALIDATION_ERROR",
    422: "VALIDATION_ERROR",
    429: "RATE_LIMITED",
}


class ApiError(Exception):
    """业务异常：直接映射为统一错误信封。"""

    def __init__(self, status_code: int, code: str, message: str,
                 detail: Any = None, headers: dict[str, str] | None = None) -> None:
        super().__init__(message)
        self.status_code = int(status_code)
        self.code = code
        self.message = message
        self.detail = detail
        self.headers = headers or {}


def request_id_of(request: Request) -> str:
    return getattr(request.state, "request_id", "") or ""


def error_body(code: str, message: str, request_id: str = "", detail: Any = None) -> dict:
    payload: dict[str, Any] = {
        "error": {"code": code, "message": message, "request_id": request_id},
    }
    if detail is not None:
        payload["error"]["detail"] = detail
    return payload


def error_response(request: Request, status_code: int, code: str, message: str,
                   detail: Any = None, headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=error_body(code, message, request_id_of(request), detail),
        headers=headers,
    )


# ---------------------------------------------------------------- handlers

async def api_error_handler(request: Request, exc: ApiError) -> JSONResponse:
    return error_response(request, exc.status_code, exc.code, exc.message, exc.detail, exc.headers)


async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    code = STATUS_TO_CODE.get(int(exc.status_code), "INTERNAL" if exc.status_code >= 500 else "VALIDATION_ERROR")
    message = str(exc.detail) if exc.detail else code
    return error_response(request, int(exc.status_code), code, message,
                          headers=getattr(exc, "headers", None))


async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    problems = []
    for item in (exc.errors() or [])[:8]:
        loc = ".".join(str(part) for part in (item.get("loc") or []))
        problems.append({"field": loc, "message": str(item.get("msg") or "")})
    return error_response(request, 422, "VALIDATION_ERROR", "请求参数校验失败", problems)


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    rid = request_id_of(request)
    log.exception("未处理异常 request_id=%s path=%s", rid, request.url.path, exc_info=exc)
    return error_response(request, 500, "INTERNAL", "服务器内部错误")


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ApiError, api_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)  # type: ignore[arg-type]
    app.add_exception_handler(RequestValidationError, validation_exception_handler)  # type: ignore[arg-type]
    app.add_exception_handler(Exception, unhandled_exception_handler)
