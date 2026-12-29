# -*- coding: utf-8 -*-
"""FastAPI 应用入口（契约 §8 固定：`uvicorn api.main:app`）。

职责：
- 组装中间件（request_id / metrics / CSRF / 安全头）与异常处理（统一错误信封）；
- 挂载全部 /api 路由 + 根路径健康检查 /healthz /readyz /metrics；
- 启动时幂等落演示数据与账号（CR-05：离线验收用全新 SQLite 直接可登录）；
- 若 web/dist 存在则托管 SPA（E2 离线验收：FastAPI 托管 web/dist）。
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from api import config
from api.errors import register_exception_handlers
from api.middleware import CsrfMiddleware, MetricsMiddleware, RequestContextMiddleware
from api.routers import admin as admin_router
from api.routers import auth as auth_router
from api.routers import claims, quality, claim_import, reports, workload_summary
from api.routers import trial as trial_router
from api.routers import chat as chat_router
from api.routers import health as health_router
from api.routers import policy as policy_router
from api.routers import student as student_router
from api.routers import teacher as teacher_router

logger = logging.getLogger("campus_api")

# 版本号唯一来源见 api/version.py（/healthz、/ 根响应、OpenAPI 元信息都取它）
from api.version import VERSION as _VERSION

API_DESCRIPTION = """智策中枢 v2.1.0 后端 API。

- 认证：`POST /api/auth/login` 下发 HttpOnly `campus_session`（8h JWT）+ 非 HttpOnly `csrf_token`；
  写请求需带 `X-CSRF-Token`（与 csrf_token Cookie 一致）。
- 权限：student / teacher / admin；policy 发布回滚与 /api/admin/* 仅 admin。
- 匿名：`POST /api/chat[/stream]` 允许匿名，仅限制度/流程类意图白名单，10 次/分钟/IP。
- SSE：`meta → trace* → token* → citations → verify → done`；error 任意点终止；15s `: ping`。
- 错误信封：`{"error": {"code", "message", "request_id"}}`。
"""


@asynccontextmanager
async def lifespan(app: FastAPI):
    """启动时建表 + seed 演示数据/账号（失败不阻塞启动，由 /readyz 暴露状态）。"""
    try:
        from api.seed import ensure_startup_seed

        info = ensure_startup_seed()
        logger.info("启动 seed 完成：%s", info)
    except Exception:  # noqa: BLE001 - 启动失败不应让进程直接崩
        logger.exception("启动 seed 失败")
    yield


def _mount_frontend(app: FastAPI) -> None:
    dist = config.static_dir()
    index = dist / "index.html"
    if not index.is_file():
        @app.get("/", include_in_schema=False)
        def root_info() -> dict:
            # 不再回 "docs": "/docs"：生产环境根本没有文档端点（见 create_app），
            # 开发环境把 /docs 写进根响应也只会帮攻击者省一步枚举。
            return {
                "service": "campus-agent-api",
                "version": _VERSION,
                "readyz": "/readyz",
                "web": "web/dist 尚未构建（D2/E2 构建后自动托管）",
            }
        return

    assets = dist / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets)), name="assets")

    reserved_prefixes = ("api/", "healthz", "readyz", "metrics", "docs", "redoc", "openapi.json")

    @app.get("/", include_in_schema=False)
    def spa_root() -> FileResponse:
        return FileResponse(index)

    @app.get("/{path:path}", include_in_schema=False)
    def spa_fallback(path: str):
        if path.startswith(reserved_prefixes):
            raise StarletteHTTPException(status_code=404, detail="Not Found")
        candidate = dist / path
        try:
            if candidate.is_file() and candidate.resolve().is_relative_to(dist.resolve()):
                return FileResponse(candidate)
        except (OSError, ValueError):
            pass
        return FileResponse(index)


def create_app() -> FastAPI:
    # 启动期安全校验：密钥/管理员入口不合规直接拒绝启动（生产口径，默认即生产）
    config.validate_startup_security()
    # 生产环境关闭交互式文档：/docs、/redoc、/openapi.json 会把全部端点、参数与
    # 错误码白送给外部（含仅管理员可用的 /api/admin/*），是资产测绘的起点。
    # 三处一起关：只关 docs_url 而留着 openapi_url，仍能直接拉 schema。
    expose_docs = not config.is_production()
    app = FastAPI(
        title="智策中枢 API",
        version=_VERSION,
        description=API_DESCRIPTION if expose_docs else None,
        docs_url="/docs" if expose_docs else None,
        redoc_url="/redoc" if expose_docs else None,
        openapi_url="/openapi.json" if expose_docs else None,
        lifespan=lifespan,
    )
    register_exception_handlers(app)

    # 注意：add_middleware 后加的先执行（最外层最后加）
    app.add_middleware(CsrfMiddleware)
    app.add_middleware(MetricsMiddleware)
    app.add_middleware(RequestContextMiddleware)

    for module in (auth_router, trial_router, claims, quality, claim_import, reports, workload_summary, chat_router, student_router, teacher_router,
                   policy_router, admin_router, health_router):
        app.include_router(module.router)

    _mount_frontend(app)
    return app


app = create_app()