# -*- coding: utf-8 -*-
"""根路径健康检查与指标（契约 §5.2 / CR-03 / CR-07）。"""
from __future__ import annotations

from fastapi import APIRouter, Query, Request, Response

from api import metrics, services
from api.errors import ApiError

router = APIRouter(tags=["health"])

# 允许看明细的客户端地址：只认真正的回环地址。
# 注意 Starlette 的 TestClient 默认 request.client 是 ("testclient", 50000)，
# 不是回环地址——测试要看明细必须显式构造 client=("127.0.0.1", ...)。
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})


def _is_loopback(request: Request) -> bool:
    """请求是否来自本机回环地址（不用 X-Forwarded-For：那个头谁都能伪造）。"""
    client = request.client
    host = (client.host if client else "") or ""
    return host.strip().lower() in _LOOPBACK_HOSTS


@router.get("/healthz")
def healthz() -> dict:
    from api.version import VERSION

    return {"status": "ok", "service": "campus-agent-api", "version": VERSION, "time": services.iso_now()}


@router.get("/readyz")
def readyz(request: Request, response: Response, detail: int = Query(default=0)) -> dict:
    """就绪探针。

    公开口径（默认）：只回 {"status": "ok" | "not_ready"}——这个端点不需要登录，
    原来把 db/vector/policy_index 明细全透出，等于对公网汇报内部组件与版本。
    明细口径：本机回环地址（运维在服务器上 curl 127.0.0.1）且显式 ?detail=1 才返回。
    非回环又索取明细 -> 403，让"想探测内网"的请求拿不到任何字段。
    """
    if detail and not _is_loopback(request):
        raise ApiError(403, "FORBIDDEN", "就绪明细仅限本机访问")

    db = services.db_status()
    vector = services.vector_status()
    index: dict = {}
    try:
        from policy.retrieval import index_version

        index = {"version": index_version()}
    except Exception:  # noqa: BLE001 - 检索索引不可用不影响基础就绪
        index = {"version": None}
    vector_ready = bool(vector.get("ready", True))
    ready = bool(db.get("ok")) and vector_ready
    if not ready:
        response.status_code = 503

    payload: dict = {"status": "ok" if ready else "not_ready"}
    if detail and _is_loopback(request):
        payload.update({
            "db": db,
            "vector": vector,
            "policy_index": index,
            "time": services.iso_now(),
        })
    return payload


@router.get("/metrics")
def metrics_endpoint() -> Response:
    data, content_type = metrics.payload()
    return Response(content=data, media_type=content_type)
