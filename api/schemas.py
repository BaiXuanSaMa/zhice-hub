# -*- coding: utf-8 -*-
"""请求/响应 DTO（契约 §5.3 + §10 CR-07/CR-08/N-03）。

原则：字段名严格 snake_case；请求模型做长度/枚举校验，响应以 dict 组装。
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Role = Literal["student", "teacher", "admin"]


class LoginRequest(BaseModel):
    role: Role
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class AuthUserOut(BaseModel):
    user_id: str
    role: str
    display_name: str
    college: str | None = None
    scope: str
    student_id: str | None = None
    teacher_id: str | None = None


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=8000)
    session_id: str | None = Field(default=None, max_length=64)


class FeedbackRequest(BaseModel):
    run_id: str = Field(min_length=1, max_length=64)
    rating: int = Field(ge=1, le=5)
    comment: str | None = Field(default=None, max_length=2000)


class AdvisorItem(BaseModel):
    model_config = ConfigDict(extra="allow")

    teacher_id: str = Field(min_length=1, max_length=64)
    order: int = 1
    share: float | None = None
    is_first: bool | None = None


class SimulateRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    category: str
    subcategory: str | None = None
    competition_type: str
    level: str | None = None
    award: str | None = None
    ranking_mode: str | None = None
    rank: int | None = None
    advisors: list[AdvisorItem] = Field(default_factory=list)


class ReviewRequest(BaseModel):
    rows: list[dict[str, Any]]
    headers: list[str] | None = None


class ReplyRequest(BaseModel):
    batch: dict[str, Any]
    reviewer: str | None = None
    only_failed: bool = True


class RollbackRequest(BaseModel):
    target_version_id: int
