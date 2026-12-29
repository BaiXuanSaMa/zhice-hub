# -*- coding: utf-8 -*-
"""学生端端点（契约 §5.2 + CR-06：导入只允许本人学号）。"""
from __future__ import annotations

from fastapi import APIRouter, File, Form, Request, UploadFile

from api import config, services
from api.deps import StudentUser, audit_forbidden
from api.errors import ApiError

router = APIRouter(prefix="/api/student", tags=["student"])


@router.get("/profile")
def profile(user: StudentUser) -> dict:
    return services.student_profile(services.student_id_of(user))


@router.get("/sutuo")
def sutuo(user: StudentUser) -> dict:
    return services.student_sutuo(services.student_id_of(user))


@router.get("/academic")
def academic(user: StudentUser) -> dict:
    return services.student_academic(services.student_id_of(user))


@router.post("/import")
async def import_transcript(
    request: Request,
    user: StudentUser,
    student_id: str = Form(...),
    file: UploadFile = File(...),
) -> dict:
    """导入本人 Excel 成绩单；body 里别人学号一律忽略/拒绝（CR-06）。"""
    own_id = services.student_id_of(user)
    requested = (student_id or "").strip()
    if requested and requested != own_id:
        audit_forbidden(
            request, user,
            action="student.import.deny",
            target=f"student:{requested}",
            detail={"own_student_id": own_id, "requested_student_id": requested},
            message="只能导入本人成绩单",
        )
    content_type = str(file.content_type or "").lower().split(";")[0].strip()
    allowed_mimes = {
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",  # .xlsx
        "application/vnd.ms-excel",
        "application/octet-stream",
    }
    if content_type and content_type not in allowed_mimes:
        raise ApiError(422, "VALIDATION_ERROR", f"成绩单 MIME 类型不匹配：{content_type}")
    data = await file.read()
    if len(data) > config.upload_max_bytes():
        raise ApiError(413, "VALIDATION_ERROR", "文件超过 20MB 上限")
    return services.import_transcript(own_id, file.filename or "transcript.xlsx", data,
                                      user.display_name)

@router.get("/catalog")
def catalog(user: StudentUser):
    from policy.catalog import application_catalog
    return application_catalog()
