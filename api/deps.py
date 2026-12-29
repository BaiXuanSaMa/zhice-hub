# -*- coding: utf-8 -*-
"""认证/授权依赖：Cookie 会话、JWT 解析、RBAC、数据范围与 403 审计（CR-05/06/08）。"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, NoReturn

from fastapi import Depends, Request

from api import accounts, security
from api.errors import ApiError
from data_access import repository as repo

ANONYMOUS_ROLE = "anonymous"


@dataclass(frozen=True)
class AuthUser:
    user_id: str
    role: str
    display_name: str
    college: str | None = None
    scope: str = ""
    student_id: str | None = None
    teacher_id: str | None = None

    @property
    def is_anonymous(self) -> bool:
        return self.role == ANONYMOUS_ROLE

    def to_dict(self) -> dict:
        return {
            "user_id": self.user_id,
            "role": self.role,
            "display_name": self.display_name,
            "college": self.college,
            "scope": self.scope,
            "student_id": self.student_id,
            "teacher_id": self.teacher_id,
        }


ANONYMOUS = AuthUser(
    user_id="anonymous", role=ANONYMOUS_ROLE, display_name="访客",
    college=None, scope="", student_id=None, teacher_id=None,
)


def _token_from_request(request: Request) -> str | None:
    from api import config

    token = request.cookies.get(config.session_cookie_name())
    if token:
        return token
    header = request.headers.get("Authorization") or ""
    if header.lower().startswith("bearer "):
        return header[7:].strip() or None
    return None


def _claims_to_user(claims: dict) -> AuthUser:
    return AuthUser(
        user_id=str(claims.get("sub") or ""),
        role=str(claims.get("role") or ""),
        display_name=str(claims.get("display_name") or ""),
        college=claims.get("college"),
        scope=str(claims.get("scope") or ""),
        student_id=claims.get("student_id"),
        teacher_id=claims.get("teacher_id"),
    )


def optional_user(request: Request) -> AuthUser | None:
    """可选登录：**没有 token 才返回 None**；token 存在但无效直接 401 AUTH_EXPIRED。

    原实现把"没带 token"和"token 过期/伪造"都折成 None，于是带着一个过期会话
    去访问 /api/chat 会被当成匿名调用方：不报错，而是静默降级成匿名回答
    （个人数据问题变成"请先登录"提示，或直接走匿名限流额度）。
    用户看到的是"明明登录了却说没登录"，而安全语义上更有害：
    一个被撤销/过期的会话被当成全新匿名身份继续用，前端也不会清 Cookie。
    现在区分开：无 token -> None（正常匿名）；有 token 但解不开 -> 401，让前端刷新登录态。
    """
    token = _token_from_request(request)
    if not token:
        return None
    try:
        claims = security.decode_access_token(token)
    except security.TokenError as exc:
        raise ApiError(401, "AUTH_EXPIRED", "登录状态已失效，请重新登录") from exc
    user = _claims_to_user(claims)
    if not user.user_id or not user.role or not accounts.trial_session_valid(user.user_id, claims.get("trial_session")):
        raise ApiError(401, "AUTH_EXPIRED", "登录状态已失效，请重新登录")
    return user


def current_user(request: Request) -> AuthUser:
    """强制登录；未登录 → 401 AUTH_REQUIRED，会话失效 → 401 AUTH_EXPIRED。"""
    user = optional_user(request)
    if user is None:
        raise ApiError(401, "AUTH_REQUIRED", "请先登录")
    return user


def _optional_dependency(request: Request) -> AuthUser | None:
    return optional_user(request)


def _current_dependency(request: Request) -> AuthUser:
    return current_user(request)


def roles_required(*roles: str):
    """RBAC 依赖工厂：角色不符 → 403 FORBIDDEN + audit_log。"""
    allowed = tuple(roles)

    def dependency(request: Request,
                   user: AuthUser = Depends(_current_dependency)) -> AuthUser:
        if user.role not in allowed:
            audit_forbidden(request, user, action="rbac.deny",
                            target=request.url.path,
                            detail={"allowed_roles": list(allowed), "actual_role": user.role})
        return user

    return dependency


def client_ip(request: Request) -> str:
    """客户端 IP：**只认 TCP 对端地址**，不解析 X-Forwarded-For。

    原实现信任 X-Forwarded-For 的第一个值，而这个头由客户端随便写：
    攻击者每次请求换一个伪造值，就能让匿名限流（按 IP 计数）
    和登录失败锁定（按 IP+账号计数）全部失效，还能把审计日志里的
    ip 字段污染成任意值，事后无法追责。
    真要经过反向代理，请在 nginx/traefik 侧改写该头并只在
    受信代理后面启用 ForwardedHeadersMiddleware——不要在应用里裸信。
    """
    client = request.client
    return ((client.host if client else "") or "")[:64]


def audit_forbidden(request: Request, user: AuthUser | None, *, action: str,
                    target: str, detail: dict | None = None,
                    message: str = "无权访问该资源") -> NoReturn:
    """写审计后抛 403（CR-06：所有 403 都写 audit_log）。"""
    try:
        repo.write_audit(
            actor_id=getattr(user, "user_id", None),
            action=action,
            target=target,
            detail=detail or {},
            ip=client_ip(request),
        )
    except Exception:  # noqa: BLE001 - 审计失败不能改变 403 语义
        pass
    raise ApiError(403, "FORBIDDEN", message)


def university_wide(user: AuthUser) -> bool:
    """是否有全校数据范围（admin 或 scope=全校）。"""
    return user.role == "admin" or (user.scope or "").strip() in ("全校", "all", "university")


# FastAPI 依赖别名（路由签名用）
CurrentUser = Annotated[AuthUser, Depends(_current_dependency)]
OptionalUser = Annotated[AuthUser | None, Depends(_optional_dependency)]
AdminUser = Annotated[AuthUser, Depends(roles_required("admin"))]
TeacherUser = Annotated[AuthUser, Depends(roles_required("teacher", "admin"))]
StudentUser = Annotated[AuthUser, Depends(roles_required("student"))]
