# -*- coding: utf-8 -*-
"""学业诊断工具：把"教务成绩 + 培养方案 + 素拓记录"合成一次毕业资格体检。

设计要点：
- 所有数字由代码计算，大模型只负责把结果转成自然语言，避免算错。
- 每一条结论都带 source，方便前端展示"依据从哪里来"。
"""
from __future__ import annotations

import json
from functools import lru_cache

from config.settings import RULES_DIR, SEEDS_DIR
from data_access import repository as repo
from tools import sutuo_tool

CURRICULUM_FILE = RULES_DIR / "curriculum_ds.json"


@lru_cache(maxsize=1)
def _curriculum() -> dict:
    return json.loads(CURRICULUM_FILE.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _course_module_map() -> dict[str, str]:
    """课程名 -> 培养方案模块，用于按模块汇总学分。"""
    data = json.loads((SEEDS_DIR / "courses.json").read_text(encoding="utf-8"))
    courses = data.get("courses", data if isinstance(data, list) else [])
    return {c["name"]: c.get("module", "unknown") for c in courses}


MODULE_NAMES = {
    "general_required": "通识必修",
    "general_elective": "通识选修",
    "discipline_base": "学科基础",
    "major_required": "专业必修",
    "major_elective": "专业选修",
    "practice": "实践环节",
    "sutuo": "素质拓展",
    "unknown": "其他",
}


def _sutuo_state(student_id: str, edu_type: str) -> dict:
    records = repo.get_sutuo_records(student_id)
    diag = sutuo_tool.diagnose(records, edu_type)
    plan = sutuo_tool.plan_remaining(records, edu_type)
    return {"diagnosis": diag, "plan": plan}


def progress(student_id: str) -> dict:
    """毕业资格体检：学分、挂科、模块缺口、素拓、论文。"""
    student = repo.get_student(student_id)
    if not student:
        return {"found": False, "reason": f"未找到学号为 {student_id} 的学生"}

    cur = _curriculum()
    courses = repo.get_courses(student_id)
    passed = [c for c in courses if c.get("passed")]
    failed = [c for c in courses if not c.get("passed")]
    passed_credits = round(sum(float(c["credit"]) for c in passed), 2)
    total_required = float(cur.get("total_required", 162))
    remaining = round(max(0.0, total_required - passed_credits), 2)

    # 按模块汇总
    cmap = _course_module_map()
    module_stats: dict[str, dict] = {}
    for c in courses:
        mod = cmap.get(c["course_name"], "unknown")
        m = module_stats.setdefault(mod, {"module": mod, "name": MODULE_NAMES.get(mod, "其他"),
                                          "earned": 0.0, "course_count": 0, "failed": 0})
        m["course_count"] += 1
        if c.get("passed"):
            m["earned"] = round(m["earned"] + float(c["credit"]), 2)
        else:
            m["failed"] += 1

    # 培养方案里各模块的"参考学分"（当前为占位值，界面需标注）
    plan_modules = []
    modules_cfg = cur.get("modules") or []
    if isinstance(modules_cfg, dict):  # 兼容 {id: {...}} 写法
        modules_cfg = [{"id": k, **(v or {})} for k, v in modules_cfg.items()]
    for cfg in modules_cfg:
        key = cfg.get("id") or cfg.get("module") or ""
        got = module_stats.get(key, {}).get("earned", 0.0)
        need = float(cfg.get("required", cfg.get("credits", 0)) or 0)
        module_verified = bool(cfg.get("verified"))
        # 模块学分未核实时**不输出缺口**：curriculum_ds.json 里这些 required 是
        # 占位估算值（verified=false）。拿估算值减真实已修学分得出的"缺口"看着像
        # 结论，其实是噪声——学生照着它去补课就是被误导。此时 gap 置 None，
        # 前端据此不画参考线，只保留"总学分"这一条已核实的结论。
        gap = round(max(0.0, need - got), 2) if module_verified else None
        plan_modules.append({
            "module": key,
            "name": cfg.get("name") or MODULE_NAMES.get(key, key),
            "earned": round(got, 2),
            "reference": need,
            "gap": gap,
            "verified": module_verified,
        })
    verified = bool(cur.get("verified"))

    sutuo = _sutuo_state(student_id, student.get("edu_type", "本科"))
    diag = sutuo["diagnosis"]

    checklist = [
        {
            "item": "总学分",
            "ok": passed_credits >= total_required,
            "detail": f"已修 {passed_credits:g} / 需 {total_required:g} 学分",
            "source": cur.get("source", "培养方案"),
        },
        {
            "item": "必修课程无挂科",
            "ok": len(failed) == 0,
            "detail": "全部通过" if not failed else f"不及格 {len(failed)} 门：" +
                      "、".join(f"{c['course_name']}({c['credit']:g}学分)" for c in failed),
            "source": "教务系统成绩",
        },
        {
            "item": "素质拓展学分",
            # 达标判据只认 total_gap（strict_ok）；cross_ok 表示"总学分达标但模块不均衡"，
            # 那是规划建议维度，不是达标判据。
            "ok": diag["strict_ok"],
            "detail": f"已获 {diag['total_earned']:g} / 需 {diag['total_required']:g} 学分（{diag['verdict']}）",
            "source": "《大学生素质拓展学分实施办法》",
        },
        {
            "item": "毕业设计（论文）",
            "ok": bool(student.get("thesis_passed")),
            "detail": "已完成答辩" if student.get("thesis_passed") else "未完成（以学院安排为准）",
            "source": "培养方案实践环节",
        },
    ]

    return {
        "found": True,
        "student": {
            "student_id": student["student_id"],
            "name": student["name"],
            "college": student.get("college", ""),
            "major": student.get("major", ""),
            "grade": student.get("grade", ""),
            "completed_semesters": student.get("completed_semesters", 0),
        },
        "curriculum": {
            "total_credits": total_required,
            "modules_verified": verified,
            "source": cur.get("source", ""),
            "note": cur.get("note", ""),
        },
        "credits": {
            "passed": passed_credits,
            "required": total_required,
            "remaining": remaining,
            "failed_count": len(failed),
            "course_count": len(courses),
        },
        "failed_courses": [
            {"course_name": c["course_name"], "credit": c["credit"], "term": c.get("term", ""),
             "score": c.get("score")}
            for c in failed
        ],
        "modules": plan_modules,
        "sutuo": diag,
        "sutuo_plan": sutuo["plan"],
        "checklist": checklist,
        "ready": all(c["ok"] for c in checklist),
    }


def course_lookup(student_id: str, keyword: str = "") -> dict:
    """查某门课的成绩，或列出不及格课程。"""
    courses = repo.get_courses(student_id)
    if not courses:
        return {"found": False, "reason": "没有该学生的成绩数据"}
    kw = (keyword or "").strip()
    if not kw:
        rows = [c for c in courses if not c.get("passed")]
        return {"found": bool(rows), "mode": "failed", "courses": rows}
    rows = [c for c in courses if kw in c["course_name"]]
    return {"found": bool(rows), "mode": "keyword", "keyword": kw, "courses": rows}
