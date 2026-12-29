# -*- coding: utf-8 -*-
"""教师数据范围判定 —— 全项目唯一真相（W1-S8 / W2）。

背景（本轮修复的核心缺陷）：
    REST 路径 /api/teacher/workload 有严格范围校验（查别人 -> 403 + 审计），
    但**对话路径**完全没有：任何登录用户（含学生、匿名）在聊天框输入
    "T9900001 2024 年工作量汇总" 就能拿到该教师全年工作量与项目明细，
    且不写任何 audit_log。评审已实测复现。

本模块只做纯判定，不依赖 FastAPI / Request，因此可被 api/ 与 agent/ 同时复用：
    - api/routers/teacher.py      -> resolve_workload_teacher()（拒绝时抛 ApiError）
    - agent/tools_registry.py     -> check_workload_teacher()（拒绝时返回 ok=False）

约定（改动前请先读这里）：
    * university_wide = role == "admin" 或 scope 属于 ("全校", "all", "university")
    * 全校范围：必须显式指定 teacher_id，否则拒绝（不猜、不回落到自己）
    * 非全校范围：只能查自己；请求其它工号一律拒绝（fail-closed）
    * 教师未绑工号：一律拒绝（绝不回落到全校）
    * 调用方负责写审计（本模块不写库，便于单测）
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

# 视为"全校数据范围"的 scope 取值（与 api/deps.py:university_wide 保持同一口径）
UNIVERSITY_WIDE_SCOPES: tuple[str, ...] = ("全校", "all", "university")

# 拒绝原因码（前端/测试/审计按码判断，不要匹配中文文案）
DENY_NEED_TEACHER_ID = "need_teacher_id"
DENY_NO_OWN_TEACHER_ID = "no_own_teacher_id"
DENY_CROSS_TEACHER = "cross_teacher"

# 对应的用户可见文案
_MESSAGES = {
    DENY_NEED_TEACHER_ID: "查询工作量需要指定 teacher_id",
    DENY_NO_OWN_TEACHER_ID: "当前账号未绑定教师工号",
    DENY_CROSS_TEACHER: "无权查看其他教师的工作量",
}


def is_university_wide(role: str | None, scope: str | None) -> bool:
    """是否有全校数据范围（admin 或 scope=全校）。"""
    if (role or "").strip() == "admin":
        return True
    return (scope or "").strip() in UNIVERSITY_WIDE_SCOPES


@dataclass(frozen=True)
class ScopeDecision:
    """一次范围判定的结果。`allowed=False` 时 `teacher_id` 恒为空串。"""

    allowed: bool
    teacher_id: str = ""
    code: str = ""
    message: str = ""

    def __bool__(self) -> bool:  # 便于 if decision:
        return self.allowed


def _deny(code: str) -> ScopeDecision:
    return ScopeDecision(allowed=False, teacher_id="", code=code, message=_MESSAGES[code])


def check_workload_teacher(
    *,
    role: str | None,
    scope: str | None,
    own_teacher_id: str | None,
    requested_teacher_id: str | None,
) -> ScopeDecision:
    """判定"能否查询该教师的工作量"，返回可查询的工号。

    纯函数：不抛异常、不写库。REST 层与智能体工具层都调用它。
    """
    requested = (requested_teacher_id or "").strip()

    if is_university_wide(role, scope):
        if not requested:
            return _deny(DENY_NEED_TEACHER_ID)
        return ScopeDecision(allowed=True, teacher_id=requested)

    own = (own_teacher_id or "").strip()
    if not own:
        return _deny(DENY_NO_OWN_TEACHER_ID)
    if requested and requested != own:
        return _deny(DENY_CROSS_TEACHER)
    return ScopeDecision(allowed=True, teacher_id=own)


def decision_from_user(user: Any, requested_teacher_id: str | None) -> ScopeDecision:
    """从 AuthUser（或任何带 role/scope/teacher_id 的对象）得出判定。"""
    return check_workload_teacher(
        role=getattr(user, "role", None),
        scope=getattr(user, "scope", None),
        own_teacher_id=getattr(user, "teacher_id", None),
        requested_teacher_id=requested_teacher_id,
    )


__all__ = [
    "UNIVERSITY_WIDE_SCOPES",
    "DENY_NEED_TEACHER_ID",
    "DENY_NO_OWN_TEACHER_ID",
    "DENY_CROSS_TEACHER",
    "ScopeDecision",
    "is_university_wide",
    "check_workload_teacher",
    "decision_from_user",
]
