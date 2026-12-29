# -*- coding: utf-8 -*-
"""成绩单导入不得污染学生档案（W2 数据正确性回归）。

背景：旧实现 sync_transcript() 把上传文件里的 summary 汇总值直接写进学生档案，
并且 upsert_student() 对缺列字段一律覆盖成空。后果是：
  1. 上传一份不含"学院"列的 Excel，学生的 college 会被洗成空字符串；
     而学院是教师端数据范围的唯一依据——学生就此从本院教师视野里消失；
  2. 文件里手写的合计（经常与明细不符）会覆盖掉真实统计，学业预警跟着出错。
"""
from __future__ import annotations

import io

import pytest
from openpyxl import Workbook

from data_access import bootstrap, repository as repo
from data_access.providers import parse_excel


def _xlsx(rows: list[list[object]]) -> bytes:
    """按行写一个最小 xlsx（首行为表头）。"""
    wb = Workbook()
    ws = wb.active
    for row in rows:
        ws.append(row)
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


COURSE_ROWS = [
    ["学期", "课程代码", "课程名称", "学分", "成绩", "课程性质"],
    ["2023-2024-1", "C001", "高等数学", 5, 88, "必修"],
    ["2023-2024-1", "C002", "大学物理", 4, 52, "必修"],   # 挂科
    ["2023-2024-2", "C003", "程序设计", 3, 91, "必修"],
]


def test_import_preserves_college_when_column_missing(db_engine):
    """不含学院列的成绩单导入后，档案里的学院必须保持原值。"""
    repo.upsert_student({
        "student_id": "9900000001",
        "name": "示例学生01",
        "college": "示例学院",
        "major": "演示数据技术",
        "grade": 2024,
        "edu_type": "本科",
    })

    payload = parse_excel(_xlsx(COURSE_ROWS))
    payload["student"] = {"student_id": "9900000001", "name": "示例学生01"}
    summary = bootstrap.sync_transcript(payload, source="excel")

    student = repo.get_student("9900000001")
    assert student is not None
    # 关键断言：学院/专业/年级/培养类型都还在
    assert student["college"] == "示例学院"
    assert student["major"] == "演示数据技术"
    assert student["grade"] == 2024
    assert student["edu_type"] == "本科"
    assert summary["student_id"] == "9900000001"


def test_import_recomputes_totals_from_course_rows(db_engine):
    """汇总值一律由课程行重算，不接受上传文件里的合计。"""
    repo.upsert_student({"student_id": "2024010102", "name": "李华", "college": "示例学院"})

    payload = parse_excel(_xlsx(COURSE_ROWS))
    payload["student"] = {"student_id": "2024010102", "name": "李华"}
    # 伪造一份离谱的汇总：正确值应是 8 学分通过、1 门挂科
    payload["summary"] = {"total_credits": 999, "failed_courses": 0}
    summary = bootstrap.sync_transcript(payload, source="excel")

    assert summary["total_credits"] == pytest.approx(8.0)   # 5 + 3（大学物理挂了）
    assert summary["failed_courses"] == 1
    student = repo.get_student("2024010102")
    assert student["total_credits"] == pytest.approx(8.0)
    assert student["failed_courses"] == 1

    totals = repo.credits_summary("2024010102")
    assert totals["course_count"] == 3
    assert totals["passed_credits"] == pytest.approx(8.0)
    assert totals["failed_count"] == 1


def test_import_returns_deduplicated_course_count(db_engine):
    """同一门课重复出现在文件里只入库一次，摘要里的 course_count 也必须是去重后的数。"""
    repo.upsert_student({"student_id": "2024010103", "name": "示例学生03", "college": "示例学院"})
    payload = parse_excel(_xlsx(COURSE_ROWS + [COURSE_ROWS[1]]))
    payload["student"] = {"student_id": "2024010103", "name": "示例学生03"}
    summary = bootstrap.sync_transcript(payload, source="excel")

    assert summary["course_count"] == 3            # 而不是 4
    assert len(repo.get_courses("2024010103")) == 3


def test_import_first_time_creates_student_with_unknowns(db_engine):
    """全新学生（库里没有档案）导入：缺的字段取默认值，不报错。"""
    payload = parse_excel(_xlsx(COURSE_ROWS))
    payload["student"] = {"student_id": "2024010109", "name": "新同学"}
    bootstrap.sync_transcript(payload, source="excel")

    student = repo.get_student("2024010109")
    assert student["student_id"] == "2024010109"
    assert student["edu_type"] == "本科"
    assert student["college"] == ""        # 缺失即空，而不是莫名塞一个学院


def test_upsert_student_partial_update_keeps_other_fields(db_engine):
    """upsert_student 的"缺键不覆盖"语义单测。"""
    repo.upsert_student({"student_id": "S1", "name": "甲", "college": "示例学院", "grade": 2023})
    repo.upsert_student({"student_id": "S1", "total_credits": 30})
    student = repo.get_student("S1")
    assert student["college"] == "示例学院"
    assert student["grade"] == 2023
    assert student["name"] == "甲"
    assert student["total_credits"] == pytest.approx(30.0)


def test_seed_sutuo_records_is_per_student(db_engine):
    """任一学生已有记录时，其余学生的种子记录仍要灌进去（不再整体跳过）。"""
    from data.mock_edu import generator as gen

    students = list(gen.students().values())
    assert len(students) >= 2
    first = students[0]
    # 素拓记录对 students 有外键，先把演示学生的档案行建全（模拟"已有演示库"的现场）
    for student in students:
        repo.upsert_student({
            "student_id": student["student_id"],
            "name": student.get("name") or student["student_id"],
        })
    repo.add_sutuo_record({
        "student_id": first["student_id"],
        "item_id": "arts_reading",
        "module": "arts",
        "params": {"option": "评定合格"},
        "credits": 0.4,
        "term": "2024-2025-1",
        "evidence": "手工录入",
        "source": "manual",
    })

    count = bootstrap.seed_sutuo_records()
    assert count > 0, "有一个学生已有记录时，其余学生不应被整体跳过"
    # 第一个学生不会被重复灌入，其余学生拿到记录
    for student in students:
        assert repo.get_sutuo_records(student["student_id"]), student["student_id"]


def test_local_now_text_is_utc():
    """legacy 时间戳统一 UTC：同一时刻在不同时区机器上写入不产生混排。"""
    from datetime import datetime, timezone
    from data_access.repository import _local_now_text

    before = datetime.now(timezone.utc).replace(microsecond=0)
    text = _local_now_text()
    after = datetime.now(timezone.utc)
    parsed = datetime.strptime(text, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    assert before <= parsed <= after

