# -*- coding: utf-8 -*-
"""安全原语：口令哈希（argon2，失败回退 pbkdf2）、JWT 签发/校验、CSRF token。"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from typing import Any

import jwt
from jwt import InvalidTokenError

from api import config

# ---------------------------------------------------------------- 口令哈希

try:  # argon2-cffi（requirements 已装）；缺失时回退到标准库 pbkdf2，保证 API 可启动
    from argon2 import PasswordHasher
    from argon2.exceptions import (
        InvalidHashError,
        VerificationError,
        VerifyMismatchError,
    )

    _ARGON2_AVAILABLE = True
    _HASHER = PasswordHasher()
except Exception:  # pragma: no cover - 仅极端环境
    _ARGON2_AVAILABLE = False
    _HASHER = None

_PBKDF2_ITERATIONS = 260_000
_PBKDF2_PREFIX = "pbkdf2_sha256"


def hash_password(password: str) -> str:
    """把明文口令转成可入库的哈希。"""
    if _ARGON2_AVAILABLE and _HASHER is not None:
        return _HASHER.hash(password)
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), _PBKDF2_ITERATIONS
    )
    return f"{_PBKDF2_PREFIX}${_PBKDF2_ITERATIONS}${salt}${digest.hex()}"


def _verify_pbkdf2(stored: str, password: str) -> bool:
    try:
        _, iterations, salt, expected = stored.split("$")
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt.encode("utf-8"), int(iterations)
        )
        return hmac.compare_digest(digest.hex(), expected)
    except (ValueError, TypeError):
        return False


def verify_password(stored_hash: str | None, password: str | None) -> bool:
    """校验口令；任何异常都按失败处理（不泄露细节）。"""
    if not stored_hash or password is None:
        return False
    if stored_hash.startswith(_PBKDF2_PREFIX + "$"):
        return _verify_pbkdf2(stored_hash, password)
    if _ARGON2_AVAILABLE and _HASHER is not None:
        try:
            return bool(_HASHER.verify(stored_hash, password))
        except (VerifyMismatchError, VerificationError, InvalidHashError, ValueError):
            return False
    return False


# ---------------------------------------------------------------- JWT

class TokenError(Exception):
    """JWT 无效/过期。"""


def new_csrf_token() -> str:
    """CSRF token：随机 32 字节（base64url 后可放进非 HttpOnly Cookie）。"""
    return secrets.token_urlsafe(32)


def create_access_token(claims: dict[str, Any]) -> str:
    """签发 8h JWT；claims 至少包含 sub / role。"""
    now = int(time.time())
    payload = {**claims, "iat": now, "exp": now + config.session_ttl_seconds()}
    return jwt.encode(payload, config.jwt_secret(), algorithm=config.jwt_algorithm())


def decode_access_token(token: str) -> dict[str, Any]:
    """校验并返回 claims；失败抛 TokenError。"""
    try:
        payload = jwt.decode(
            token,
            config.jwt_secret(),
            algorithms=[config.jwt_algorithm()],
            options={"require": ["exp", "sub"]},
        )
    except InvalidTokenError as exc:
        raise TokenError(str(exc)) from exc
    if not isinstance(payload, dict) or not payload.get("sub"):
        raise TokenError("token 缺少 sub")
    return payload
