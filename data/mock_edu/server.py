# -*- coding: utf-8 -*-
"""模拟教务系统（本地 FastAPI 服务）。

为什么需要它：
  - 真实教务系统登录需要验证码 + 校园网，自动化测试不可靠；
  - 比赛演示必须可复现，评委面前不能依赖外网。
接口形状与真实系统对齐，供"数据通道适配层"对接：
  POST /api/login      登录，返回 token
  GET  /api/profile    学籍信息
  GET  /api/transcript 成绩单
启动：python -m data.mock_edu.server   （默认 127.0.0.1:8765）
"""
from __future__ import annotations

import base64
import hashlib

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel

from data.mock_edu import generator as gen

_SECRET = "demo-only-secret"

app = FastAPI(title="模拟教务系统", version="1.0")


# ---------------- 令牌 ----------------

def _make_token(student_id: str) -> str:
    raw = f"{student_id}:{hashlib.sha256((student_id + _SECRET).encode()).hexdigest()[:16]}"
    return base64.urlsafe_b64encode(raw.encode()).decode()


def _student_by_token(token: str) -> dict:
    try:
        raw = base64.urlsafe_b64decode(token.encode()).decode()
        student_id = raw.split(":", 1)[0]
    except Exception:  # noqa: BLE001 - 任何解码失败都按未授权处理
        raise HTTPException(status_code=401, detail="登录已失效，请重新登录")
    student = gen.students().get(student_id)
    if not student:
        raise HTTPException(status_code=401, detail="登录已失效，请重新登录")
    return student


# ---------------- 接口 ----------------

class LoginIn(BaseModel):
    username: str
    password: str


@app.get("/health")
def health() -> dict:
    return {"ok": True, "service": "mock-edu", "students": len(gen.students())}


@app.post("/api/login")
def login(body: LoginIn) -> dict:
    student = gen.check_login(body.username, body.password)
    if not student:
        raise HTTPException(status_code=401, detail="学号或密码错误（演示账号密码均为 demo123）")
    return {"ok": True, "token": _make_token(student["student_id"]),
            "student": gen.public_profile(student)}


@app.get("/api/profile")
def profile(token: str = Query(...)) -> dict:
    student = _student_by_token(token)
    return {"ok": True, "student": gen.public_profile(student)}


@app.get("/api/transcript")
def transcript(token: str = Query(...)) -> dict:
    return gen.build_transcript(_student_by_token(token))


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8765, log_level="warning")
