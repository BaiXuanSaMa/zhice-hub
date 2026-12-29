# -*- coding: utf-8 -*-
"""管理端端点（契约 §5.2 + CR-05：仅 admin）。"""
from __future__ import annotations

from fastapi import APIRouter, Query

from api import services
from api.deps import AdminUser

router = APIRouter(prefix="/api/admin", tags=["admin"])


@router.get("/eval/summary")
def eval_summary(user: AdminUser) -> dict:
    return services.eval_summary()


@router.get("/runs")
def runs(user: AdminUser, limit: int = Query(default=50, ge=1, le=200)) -> dict:
    return services.recent_agent_runs(limit)


@router.get("/audit")
def audit(user: AdminUser, limit: int = Query(default=50, ge=1, le=200)) -> dict:
    return services.recent_audit(limit)
