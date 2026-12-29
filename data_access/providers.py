# -*- coding: utf-8 -*-
"""数据通道适配层：把"从哪里拿学生数据"这件事隔离在一个文件里。

三种数据源，形状统一（都返回 dict：student / courses / summary）：
1. 模拟教务（推荐演示用）：HTTP 调本地 mock 服务，证明"工具真的在调接口"；
2. 本地种子兜底：mock 服务没启动时直接用同一份生成器，保证演示不翻车；
3. Excel 成绩单：学校教务系统可导出，学生自己上传，最贴近真实落地。
真实教务系统（强智科技）需要验证码 + 校园网，这里只提供连通性探测与说明，
不做自动登录——避免把验证码绕过写进比赛作品。
"""
from __future__ import annotations

import io

import requests
from openpyxl import load_workbook

from config.settings import MOCK_EDU_BASE, REAL_EDU_BASE
from data.mock_edu import generator as gen


class ProviderError(Exception):
    """数据源不可用（网络、账号、格式问题），上层统一转成友好提示。"""


# ---------------- 1. 模拟教务系统 ----------------

def fetch_from_mock(username: str, password: str, timeout: float = 8.0) -> dict:
    """登录模拟教务并拉取成绩单。失败时抛 ProviderError。"""
    try:
        resp = requests.post(
            f"{MOCK_EDU_BASE}/api/login",
            json={"username": username, "password": password},
            timeout=timeout,
        )
    except requests.RequestException as exc:
        raise ProviderError(
            f"连不上模拟教务服务（{MOCK_EDU_BASE}）。请先运行：python -m data.mock_edu.server"
        ) from exc

    if resp.status_code == 401:
        raise ProviderError("学号或密码错误（演示账号密码均为 demo123）")
    if resp.status_code != 200:
        raise ProviderError(f"模拟教务返回异常状态码：{resp.status_code}")

    token = resp.json()["token"]
    try:
        data = requests.get(
            f"{MOCK_EDU_BASE}/api/transcript", params={"token": token}, timeout=timeout
        ).json()
    except requests.RequestException as exc:
        raise ProviderError("已登录，但拉取成绩单失败，请稍后重试") from exc
    data["source"] = "mock_edu"
    return data


# ---------------- 2. 本地种子兜底 ----------------

def fetch_from_seed(username: str, password: str) -> dict:
    """不依赖 HTTP 的兜底：用同一份生成器直接产出成绩单。"""
    student = gen.check_login(username, password)
    if not student:
        raise ProviderError("学号或密码错误（演示账号密码均为 demo123）")
    data = gen.build_transcript(student)
    data["source"] = "local_seed"
    return data


# ---------------- 3. Excel 成绩单 ----------------

_ALIASES = {
    "term": ["学期", "开课学期"],
    "course_code": ["课程代码", "课程号", "课程编号", "代码"],
    "course_name": ["课程名称", "课程名"],
    "credit": ["学分", "学分值"],
    "score": ["成绩", "总评成绩", "总评"],
    "course_type": ["课程性质", "课程类型", "修读性质"],
    "passed": ["是否通过", "通过"],
}


def _pick(row: dict, field: str):
    for alias in _ALIASES[field]:
        for key, value in row.items():
            if str(key).strip().replace(" ", "") == alias:
                return value
    return None


def parse_excel(file_bytes: bytes) -> dict:
    """解析教务系统导出的成绩单 Excel（表头自动识别）。"""
    try:
        wb = load_workbook(io.BytesIO(file_bytes), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001
        raise ProviderError("无法读取该 Excel 文件，请确认是 .xlsx 格式") from exc

    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        raise ProviderError("Excel 是空的")

    header = [str(c).strip() if c is not None else "" for c in rows[0]]
    courses, warnings = [], []
    for raw in rows[1:]:
        if not raw or not any(raw):
            continue
        row = dict(zip(header, raw))
        name = _pick(row, "course_name")
        if not name:
            continue
        score = _pick(row, "score")
        passed_raw = _pick(row, "passed")
        if passed_raw is not None:
            passed = str(passed_raw).strip() in ("是", "通过", "1", "True", "true")
        else:
            passed = float(score or 0) >= 60
        try:
            credit = float(_pick(row, "credit") or 0)
        except (TypeError, ValueError):
            credit = 0.0
            warnings.append(f"课程「{name}」学分无法识别，已按 0 处理")
        courses.append({
            "term": str(_pick(row, "term") or ""),
            "course_code": str(_pick(row, "course_code") or ""),
            "course_name": str(name),
            "credit": credit,
            "score": score,
            "course_type": str(_pick(row, "course_type") or ""),
            "passed": passed,
            "module": "",
        })

    if not courses:
        raise ProviderError("没有解析到任何课程，请检查表头是否包含：学期/课程名称/学分/成绩")

    return {
        "source": "excel",
        "student": {},
        "courses": courses,
        "summary": {
            "total_credits": round(sum(c["credit"] for c in courses if c["passed"]), 1),
            "failed_courses": sum(1 for c in courses if not c["passed"]),
        },
        "warnings": warnings,
    }


# ---------------- 4. 真实教务系统：只探测，不绕过验证码 ----------------

def probe_real_system(timeout: float = 5.0) -> dict:
    """探测学校教务系统是否可达、是否启用验证码（只读 GET，不提交任何账号）。"""
    if not REAL_EDU_BASE:
        return {"reachable": False, "message": "未配置教务系统地址。"}
    try:
        resp = requests.get(REAL_EDU_BASE + "/", timeout=timeout, allow_redirects=True)
    except requests.RequestException as exc:
        return {
            "reachable": False,
            "message": "无法访问学校教务系统：请确认已连接校园网 / VPN。",
            "detail": str(exc)[:200],
        }
    html = resp.text or ""
    return {
        "reachable": resp.status_code == 200,
        "status_code": resp.status_code,
        "captcha": "yzm" in html.lower() or "验证码" in html,
        "message": "教务系统可达（需登录）" if resp.status_code == 200 else "教务系统返回异常",
        "note": "真实系统含验证码，本作品不实现自动登录；请使用 Excel 成绩单导入。",
    }
