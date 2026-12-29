# -*- coding: utf-8 -*-
"""演示数据生成器。

模拟教务系统的业务逻辑放在这里，被两处复用：
1. data/mock_edu/server.py —— 对外提供 HTTP 接口（演示"真实接口调用"）；
2. 应用启动时的离线兜底 —— 模拟服务没启动也能直接演示。
这样"演示数据"只有一份来源，不会出现两套数据对不上。
"""
from __future__ import annotations

import hashlib
import json
from functools import lru_cache

from config.settings import SEEDS_DIR


@lru_cache(maxsize=1)
def students() -> dict[str, dict]:
    data = json.loads((SEEDS_DIR / "students.json").read_text(encoding="utf-8"))
    return {s["student_id"]: s for s in data["students"]}


@lru_cache(maxsize=1)
def catalog() -> list[dict]:
    return json.loads((SEEDS_DIR / "courses.json").read_text(encoding="utf-8"))["courses"]


def score_of(student_id: str, code: str) -> int:
    """稳定哈希出 60~99 的分数，保证每次演示完全一致。

    只让 seeds 里显式指定的那门课不及格，避免随机成绩把演示数据搞乱。
    """
    digest = hashlib.md5(f"{student_id}-{code}".encode()).hexdigest()
    return 60 + int(digest[:4], 16) % 40


def term_name(grade: int, semester: int) -> str:
    """第 n 学期 -> 2023-2024-1 形式。"""
    year = grade + (semester - 1) // 2
    return f"{year}-{year + 1}-{(semester - 1) % 2 + 1}"


def public_profile(student: dict) -> dict:
    return {
        "student_id": student["student_id"],
        "name": student["name"],
        "college": student["college"],
        "major": student["major"],
        "grade": student["grade"],
        "edu_type": student["edu_type"],
    }


def check_login(username: str, password: str) -> dict | None:
    student = students().get((username or "").strip())
    if student and student["password"] == password:
        return student
    return None


def build_transcript(student: dict) -> dict:
    """按"已完成学期数"生成成绩单。"""
    done = int(student.get("completed_semesters") or 0)
    rows: list[dict] = []
    for c in catalog():
        if c["semester"] > done:
            continue
        score = score_of(student["student_id"], c["code"])
        if c["code"] == student.get("failed_course_code"):
            score = 52
        rows.append({
            "term": term_name(student["grade"], c["semester"]),
            "course_code": c["code"],
            "course_name": c["name"],
            "credit": c["credits"],
            "score": score,
            "course_type": "必修",
            "passed": score >= 60,
            "module": c["module"],
        })
    return {
        "ok": True,
        "student": public_profile(student),
        "courses": rows,
        "summary": {
            "total_credits": round(sum(r["credit"] for r in rows if r["passed"]), 1),
            "failed_courses": sum(1 for r in rows if not r["passed"]),
        },
    }
