# -*- coding: utf-8 -*-
"""认证端点：login / logout / me（契约 §5.1 + CR-05/CR-08）。"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Request, Response

from api import accounts, config, rate_limit, security
from api.deps import CurrentUser, client_ip
from api.errors import ApiError
from api.schemas import AuthUserOut, LoginRequest
from data_access import repository as repo

log = logging.getLogger("campus_api.auth")
router = APIRouter(prefix="/api/auth", tags=["auth"])

# 账号维度失败锁定：同一 (账号, IP) 在窗口内失败满 6 次即拒绝继续尝试。
# 为什么按 (账号, IP) 而不是只按账号：只按账号的话，攻击者可以拿别人的工号
# 故意把它锁死（定向拒绝服务）；只按 IP 的话，换 IP 就能继续撞库。
# limit=5 表示"允许 5 次失败"，第 6 次请求直接 429（任务清单要求「6 次失败 -> 429」）。
LOGIN_FAIL_LIMIT = 5
LOGIN_FAIL_WINDOW_SECONDS = 15 * 60


def _audit_login(action: str, username: str, request: Request,
                 *, ok: bool, reason: str = "", user_id: str | None = None) -> None:
    """登录成功/失败都写审计（含来源 IP）。审计失败不影响登录结果。

    reason 是内部原因码（unknown_user / bad_password / account_disabled /
    role_mismatch / password_not_configured / too_many_failures），
    只写进 audit_log 供事后追查，绝不回给客户端（对外统一"用户名或密码错误"）。
    """
    detail: dict = {"ok": ok}
    if reason:
        detail["reason"] = reason
    try:
        repo.write_audit(
            actor_id=user_id,
            action=action,
            target=username,
            detail=detail,
            ip=client_ip(request),
        )
    except Exception:  # noqa: BLE001 - 审计失败不能改变登录语义
        log.warning("登录审计写入失败 action=%s target=%s", action, username, exc_info=True)


def _set_session_cookies(response: Response, token: str, csrf: str) -> None:
    max_age = config.session_ttl_seconds()
    common = {
        "max_age": max_age,
        "expires": max_age,
        "path": "/",
        "secure": config.cookie_secure(),
        "samesite": config.cookie_samesite(),
    }
    response.set_cookie(config.session_cookie_name(), token, httponly=True, **common)
    response.set_cookie(config.csrf_cookie_name(), csrf, httponly=False, **common)


@router.post("/login", response_model=AuthUserOut)
def login(body: LoginRequest, request: Request, response: Response) -> dict:
    """登录：失败统一 401 + 审计；同 (账号, IP) 连续失败超限 -> 429。"""
    username = (body.username or "").strip()
    lock_key = f"login:{username}:{client_ip(request)}"
    if not rate_limit.hit(lock_key, LOGIN_FAIL_LIMIT, LOGIN_FAIL_WINDOW_SECONDS):
        _audit_login("auth.login.locked", username, request, ok=False, reason="too_many_failures")
        raise ApiError(429, "RATE_LIMITED", "登录失败次数过多，请 15 分钟后再试")

    try:
        user = accounts.authenticate(username, body.password, body.role)
    except ApiError:
        # 对外文案已在 accounts.authenticate 统一；这里只补服务端可查的失败原因
        reason = accounts.failure_reason(username, body.password, body.role)
        _audit_login("auth.login.fail", username, request, ok=False, reason=reason)
        raise

    accounts.record_login(user["user_id"])
    # 成功即清零失败窗口：否则连续成功登录也会把同一个 (账号, IP) 锁死
    rate_limit.clear(lock_key)
    _audit_login("auth.login.ok", username, request, ok=True, user_id=user["user_id"])
    token = security.create_access_token(accounts.claims_for(user))
    csrf_token = security.new_csrf_token()
    _set_session_cookies(response, token, csrf_token)
    return user


@router.post("/logout", status_code=204)
def logout() -> Response:
    response = Response(status_code=204)
    response.delete_cookie(config.session_cookie_name(), path="/")
    response.delete_cookie(config.csrf_cookie_name(), path="/")
    return response


@router.get("/me", response_model=AuthUserOut)
def me(user: CurrentUser) -> dict:
    payload = user.to_dict()
    if not payload.get("user_id"):
        raise ApiError(401, "AUTH_REQUIRED", "请先登录")
    return payload
