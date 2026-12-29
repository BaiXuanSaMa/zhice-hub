# -*- coding: utf-8 -*-
"""数据同步与演示数据初始化。

职责：
1. 把"数据通道"拿到的成绩单写进 SQLite（学生、课程）；
2. 首次启动时灌入演示数据（学生 + 素拓记录），保证开箱即可演示。
"""
from __future__ import annotations

from data.mock_edu import generator as gen
from data_access import repository as repo
from data_access.db import init_db
from tools import sutuo_tool


def sync_transcript(data: dict, source: str = "mock_edu") -> dict:
    """把一次导入结果写入数据库，返回给前端看的摘要。

    本轮修正的三条口径：
    1. **成绩单只更新本通道字段**：学生档案（学院/专业/年级/培养类型）只在数据里真的带了
       才覆盖，缺列时保留库中原值——否则上传一份不含学院列的 Excel 就会把学院洗成空，
       而学院是教师端数据范围校验的依据（wash 掉等于把学生踢出本院的可见范围）。
    2. **汇总值一律重算**：total_credits / failed_courses 由 repo.credits_summary()
       从课程行重新统计，不接受上传文件里手写的合计（Excel 的合计经常与明细不符）。
    3. course_count 用 save_courses 返回的真实写入条数（去重后），不用入参长度。
    """
    student = data.get("student") or {}
    if not student.get("student_id"):
        raise ValueError("导入数据缺少学号，无法入库")

    courses = data.get("courses") or []

    # 第一步：先落档案（只带数据里真实存在的键，缺键不覆盖）；课程有外键，必须先有学生行
    repo.upsert_student(student)
    written = repo.save_courses(student["student_id"], courses)

    # 第二步：学分/挂科由课程明细重算，覆盖上传汇总值
    totals = repo.credits_summary(student["student_id"])
    total_credits = totals.get("passed_credits", 0.0)
    failed_count = totals.get("failed_count", 0)
    repo.upsert_student({
        "student_id": student["student_id"],
        "total_credits": total_credits,
        "failed_courses": failed_count,
    })
    return {
        "student_id": student["student_id"],
        "name": student.get("name", ""),
        "course_count": written,
        "total_credits": total_credits,
        "failed_courses": failed_count,
        "source": data.get("source", source),
    }


def seed_sutuo_records(force: bool = False) -> int:
    """把种子素拓记录写入数据库（学分由规则引擎计算，不直接写死）。

    幂等口径（本轮修正）：**按学生逐个判断**，而不是"库里只要有一条就整体跳过"。
    旧实现下，只要有一个学生已有记录（例如他刚自己申报了一条），其余演示学生的
    种子记录就永远灌不进去，演示现场会出现"一半学生没数据"。force=True 时全量重灌。
    """
    count = 0
    for student in gen.students().values():
        if not force and repo.get_sutuo_records(student["student_id"]):
            continue  # 该学生已有记录，跳过；不影响其他学生
        for rec in student.get("sutuo", []):
            try:
                calc = sutuo_tool.calc_item(rec["item_id"], rec.get("params", {}))
            except ValueError:
                continue  # 规则里不存在的条目直接跳过，避免脏数据
            repo.add_sutuo_record({
                "student_id": student["student_id"],
                "item_id": calc["item_id"],
                "module": calc["module"],
                "params": calc["params"],
                "credits": calc["credits"],
                "term": rec.get("term", ""),
                "evidence": "演示种子数据",
                "source": "seed",
            })
            count += 1
    return count


def ensure_seeded() -> dict:
    """应用启动时调用：建表 + 首次灌入演示数据（幂等）。"""
    init_db()
    existing = repo.list_students()
    if existing:
        return {"seeded": False, "students": len(existing)}

    for student in gen.students().values():
        sync_transcript(gen.build_transcript(student), source="seed")
    records = seed_sutuo_records(force=True)
    return {"seeded": True, "students": len(gen.students()), "sutuo_records": records}
