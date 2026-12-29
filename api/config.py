# -*- coding: utf-8 -*-
"""API 层配置（只属于 api/ scope；不修改 config/settings.py，CR-03R）。

全部配置项都从环境变量读取（函数式读取，便于测试 monkeypatch / 单进程内切换）。
"""
from __future__ import annotations

import logging
import os
import secrets
from pathlib import Path

from config.settings import BASE_DIR, offline_mode

log = logging.getLogger("campus_api.config")

_TRUE = {"1", "true", "yes", "on", "y"}


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in _TRUE


# ---------------------------------------------------------------- 会话 / Cookie

# 生产判定改成**黑名单**（W1 安全修复）：只有显式声明为开发/测试环境才降级，
# 其余一律按生产处理。原实现是白名单（只有 APP_ENV=production 才算生产），
# 于是「忘了设 APP_ENV」= 静默打开 demo 账号 + 演示数据 + /docs，
# 这是最容易误上公网的一类后门；默认安全（fail-closed）才是正确口径。
_DEV_ENVS = {"dev", "development", "local", "test", "testing"}
# 占位词：密钥/口令里出现这些片段即视为占位串（生产拒绝启动）
_PLACEHOLDER_KEYWORDS = ("change", "your", "example", "placeholder", "secret", "password")
_MIN_SECRET_LENGTH = 32
# 管理员引导口令的最小长度（生产）：它是所有权限的入口，比 JWT_SECRET 更该硬约束
_BOOTSTRAP_PASSWORD_MIN_LENGTH = 12
# 开发/测试环境的兜底密钥：每进程随机生成，绝不使用固定串（C2-03）
_RUNTIME_DEV_SECRET = secrets.token_urlsafe(32)


def app_env() -> str:
    """部署环境标识：APP_ENV（或 ENVIRONMENT）；未设置返回空串 = 按生产对待。"""
    return (os.getenv("APP_ENV") or os.getenv("ENVIRONMENT") or "").strip().lower()


def is_production() -> bool:
    """是否按生产处理：**默认就是生产**，只有显式 dev/development/local/test/testing 才放行。"""
    return app_env() not in _DEV_ENVS


def explicit_jwt_secret() -> str:
    return (os.getenv("JWT_SECRET") or os.getenv("SESSION_SECRET") or "").strip()


def _has_placeholder(secret: str) -> bool:
    """是否含占位词片段（子串匹配）。

    原实现只做**整串**等值比对（例如整串恰为 "change-me" 才拒绝），
    于是 "change-me-please-0123456789abcdef" / "your-secret-key-0123456789" 这类
    「占位词 + 凑长度」的串能通过 32 字节检查，等于没检查。
    改成子串匹配后，"secret" / "password" 这类词出现在任何位置都算占位。
    """
    lowered = (secret or "").strip().lower()
    return any(keyword in lowered for keyword in _PLACEHOLDER_KEYWORDS)


def _weak_secret(secret: str) -> bool:
    """过短或占位值视为弱密钥（生产拒绝启动，开发回退到每进程随机密钥）。"""
    if not secret:
        return True
    if len(secret) < _MIN_SECRET_LENGTH:
        return True
    return _has_placeholder(secret)


def _bootstrap_credentials_configured() -> bool:
    """生产是否配置了任一可用管理员入口（引导账号 或 ADMIN_TEACHER_IDS）。"""
    return bool(
        (admin_bootstrap_username() and admin_bootstrap_password())
        or admin_teacher_ids()
    )


def validate_startup_security() -> None:
    """启动期安全校验：生产环境密钥/管理员入口不合规时直接拒绝启动。

    三类硬失败（生产）：
    1. JWT_SECRET 缺失 / 过短 / 含占位词；
    2. ADMIN_BOOTSTRAP_PASSWORD 过短或含占位词（配了引导管理员就必须是强口令）；
    3. 没有任何管理员入口（ADMIN_BOOTSTRAP_* 与 ADMIN_TEACHER_IDS 全空）——
       这种进程能起来，但**谁都登不进**，运维只能靠改库救场，属于必须前置拦下的配置错误。
    """
    secret = explicit_jwt_secret()
    if is_production():
        if not secret:
            raise RuntimeError(
                "JWT_SECRET 未配置：生产环境拒绝启动（请设置 >= 32 字节的随机密钥）"
            )
        if _weak_secret(secret):
            raise RuntimeError(
                "JWT_SECRET 过短或为占位值：生产环境拒绝启动"
                f"（要求 >= {_MIN_SECRET_LENGTH} 字节，且不含 {'/'.join(_PLACEHOLDER_KEYWORDS)} 等占位词）"
            )
        password = admin_bootstrap_password()
        if password:
            if len(password) < _BOOTSTRAP_PASSWORD_MIN_LENGTH:
                raise RuntimeError(
                    "ADMIN_BOOTSTRAP_PASSWORD 过短：生产环境拒绝启动"
                    f"（要求 >= {_BOOTSTRAP_PASSWORD_MIN_LENGTH} 字节）"
                )
            if _has_placeholder(password):
                raise RuntimeError(
                    "ADMIN_BOOTSTRAP_PASSWORD 含占位词：生产环境拒绝启动"
                    f"（不得包含 {'/'.join(_PLACEHOLDER_KEYWORDS)} 等片段）"
                )
        if not _bootstrap_credentials_configured():
            raise RuntimeError(
                "生产环境没有任何管理员入口：ADMIN_BOOTSTRAP_USERNAME/PASSWORD 与 "
                "ADMIN_TEACHER_IDS 全为空时拒绝启动（否则服务能起来但谁都无法登录）"
            )
        return
    if secret and not _weak_secret(secret):
        return
    log.warning(
        "JWT_SECRET 未配置或过弱：使用每进程随机开发密钥（仅限离线/开发/测试）；"
        "生产部署请设置 APP_ENV=production + JWT_SECRET"
    )


def jwt_secret() -> str:
    """JWT 签名密钥。

    - 显式配置且足够强：使用配置值；
    - 生产（is_production()，默认即生产）：缺失/过短/占位 → 抛 RuntimeError（启动期已拒绝，运行期兜底）；
    - 开发/离线/测试：使用每进程随机生成的 secrets.token_urlsafe(32)（绝不用固定串）。
    """
    secret = explicit_jwt_secret()
    if is_production():
        if _weak_secret(secret):
            raise RuntimeError("JWT_SECRET 未配置或过弱：拒绝签发/校验会话（生产环境）")
        return secret
    if secret and not _weak_secret(secret):
        return secret
    return _RUNTIME_DEV_SECRET


def jwt_algorithm() -> str:
    return "HS256"


def session_hours() -> int:
    raw = os.getenv("SESSION_HOURS") or os.getenv("CAMPUS_SESSION_TTL_HOURS") or "8"
    try:
        return max(1, int(raw))
    except ValueError:
        return 8


def session_ttl_seconds() -> int:
    return session_hours() * 3600


def session_cookie_name() -> str:
    return "campus_session"


def csrf_cookie_name() -> str:
    return "csrf_token"


def cookie_secure() -> bool:
    """Cookie 是否加 Secure。

    生产**无条件 True**：原实现是 _env_bool("SESSION_COOKIE_SECURE", True)，
    只要有人写了 SESSION_COOKIE_SECURE=0（本地调试的模板很容易被复制到服务器），
    生产会话 Cookie 就会丢掉 Secure，明文 HTTP 下可被中间人截获。
    调试确实要关的话请显式声明 APP_ENV=development，而不是在生产里关安全属性。
    """
    if is_production():
        return True
    return _env_bool("SESSION_COOKIE_SECURE", not offline_mode())


def cookie_samesite() -> str:
    return os.getenv("SESSION_COOKIE_SAMESITE", "lax").strip().lower() or "lax"


# ---------------------------------------------------------------- 账号 / 演示口令

def demo_login_allowed() -> bool:
    """是否允许 demo 账号/演示口令登录。

    生产始终关闭；开发环境显式 ALLOW_DEMO_LOGIN=1 才允许（离线验收/演示场景）。
    """
    if is_production():
        return False
    raw = os.getenv("ALLOW_DEMO_LOGIN")
    if raw is None or not raw.strip():
        return not is_production()
    return raw.strip().lower() in _TRUE


def seed_demo_data() -> bool:
    """是否在空库启动时灌入虚构学生/素拓演示数据。

    生产始终关闭；开发环境离线验收/演示显式 SEED_DEMO_DATA=1。
    """
    if is_production():
        return False
    raw = os.getenv("SEED_DEMO_DATA")
    if raw is None or not raw.strip():
        return not is_production()
    return raw.strip().lower() in _TRUE


def admin_teacher_ids() -> set[str]:
    """CR-05：教师工号命中该集合 → role=admin。

    生产默认不给任何教师 admin（必须显式 ADMIN_TEACHER_IDS 或 ADMIN_BOOTSTRAP_*）；
    只有非生产/离线演示才默认 T9900002。
    """
    raw = os.getenv("ADMIN_TEACHER_IDS")
    if raw is None:
        raw = "" if is_production() else "T9900002"
    return {item.strip() for item in raw.split(",") if item.strip()}


def admin_bootstrap_username() -> str:
    return (os.getenv("ADMIN_BOOTSTRAP_USERNAME") or "").strip()


def admin_bootstrap_password() -> str:
    return (os.getenv("ADMIN_BOOTSTRAP_PASSWORD") or "").strip()


def _demo_password_guard(explicit: str, env_name: str) -> str | None:
    """演示口令统一闸门（教师/学生共用，避免两条路径口径不一致）。

    规则：
    - 生产 + 未显式允许 demo 登录 -> 丢弃（就算配了 TEACHER_DEMO_PASSWORD 也不认）；
    - 生产 + 允许 demo 登录，但口令是占位词/过短 -> 丢弃并告警（演示口令也是登录入口，
      不能因为"只是演示"就放过 "demo123" 以外的弱口令）；
    - 非生产：照常放行。
    """
    if is_production():
        if not demo_login_allowed():
            return None
        if _weak_secret(explicit):
            log.warning(
                "%s 在生产演示模式下过短或含占位词，已忽略（要求 >= %d 字节且非占位串）",
                env_name, _MIN_SECRET_LENGTH,
            )
            return None
    return explicit


def teacher_demo_password() -> str | None:
    """教师演示口令：显式环境变量 > 离线 demo123；生产默认禁用。"""
    explicit = (os.getenv("TEACHER_DEMO_PASSWORD") or "").strip()
    if explicit:
        return _demo_password_guard(explicit, "TEACHER_DEMO_PASSWORD")
    if not demo_login_allowed():
        return None
    return "demo123" if offline_mode() else None


def student_demo_password() -> str | None:
    """学生演示口令：显式环境变量 > 复用教师演示口令。

    原本这里缺 _demo_password_guard：生产下只要写了 STUDENT_DEMO_PASSWORD=demo123
    就无条件生效，而教师那条路径是被闸门拦住的——同一个安全属性两条路径两种口径。
    """
    explicit = (os.getenv("STUDENT_DEMO_PASSWORD") or "").strip()
    if explicit:
        return _demo_password_guard(explicit, "STUDENT_DEMO_PASSWORD")
    return teacher_demo_password()


# ---------------------------------------------------------------- 上传 / 限流 / SSE

def upload_max_bytes() -> int:
    try:
        mb = float(os.getenv("UPLOAD_MAX_MB", "20"))
    except ValueError:
        mb = 20.0
    return int(mb * 1024 * 1024)


def policy_upload_extensions() -> tuple[str, ...]:
    return (".pdf", ".docx", ".md")


def anonymous_rate_limit() -> int:
    try:
        return max(1, int(os.getenv("ANONYMOUS_RATE_LIMIT", "10")))
    except ValueError:
        return 10


def anonymous_rate_window_seconds() -> int:
    try:
        return max(1, int(os.getenv("ANONYMOUS_RATE_WINDOW", "60")))
    except ValueError:
        return 60


def sse_ping_seconds() -> float:
    try:
        return max(0.05, float(os.getenv("SSE_PING_SECONDS", "15")))
    except ValueError:
        return 15.0


# ---------------------------------------------------------------- 静态资源 / 杂项

def static_dir() -> Path:
    raw = (os.getenv("STATIC_DIR") or os.getenv("WEB_DIST_DIR") or "").strip()
    if raw:
        return Path(raw).expanduser()
    return BASE_DIR / "web" / "dist"


def request_id_header() -> str:
    return "X-Request-ID"


def max_history_messages() -> int:
    try:
        return max(2, int(os.getenv("CHAT_HISTORY_MESSAGES", "8")))
    except ValueError:
        return 8


def session_title_max_chars() -> int:
    try:
        return max(8, int(os.getenv("CHAT_TITLE_MAX_CHARS", "40")))
    except ValueError:
        return 40