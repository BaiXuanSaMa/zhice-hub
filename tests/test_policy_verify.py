# -*- coding: utf-8 -*-
"""逐句校验测试：数字可回查、引用越界、结论与工具结果一致。"""
from __future__ import annotations

from policy.verify import verify_answer

HITS = [{
    "text": "国家级一等奖（金奖）7 分；省级一等奖 5 分；论文封顶 5 分。",
    "snippet": "国家级一等奖（金奖）7 分",
    "heading_path": "附件 1 表 1",
    "source": "01_素质拓展学分实施办法.md",
}]
CITATIONS = [{
    "source": "01_素质拓展学分实施办法.md",
    "heading": "附件 1 表 1",
    "clause": "表 1",
    "score": 0.9,
    "snippet": "国家级一等奖（金奖）7 分",
}]
TOOL_RESULT = {
    "ok": True,
    "tool": "sutuo_calc",
    "data": {"item_id": "academic_top_competition", "credits": 7.0, "params": {"level": "国家级"}},
}


def test_pass_for_verifiable_answer():
    result = verify_answer("本次可记 7 学分，见 [资料1]。", TOOL_RESULT, CITATIONS, HITS, "sutuo_calc")
    assert result["pass"]
    assert result["problems"] == []
    assert result["unsupported_numbers"] == []
    assert result["unsupported_citations"] == []


def test_number_format_normalized():
    result = verify_answer("本次可记 7 学分。", TOOL_RESULT, [], HITS, "sutuo_calc")
    assert result["pass"], result


def test_fabricated_number_blocked():
    result = verify_answer("本次可记 9.9 学分。", TOOL_RESULT, [], HITS, "sutuo_calc")
    assert not result["pass"]
    assert "9.9" in result["unsupported_numbers"]
    assert any("数字" in problem for problem in result["problems"])


def test_citation_out_of_range_blocked():
    result = verify_answer("按办法执行 [资料3]。", TOOL_RESULT, CITATIONS, HITS, "handbook_qa")
    assert not result["pass"]
    assert result["unsupported_citations"] == [3]


def test_citation_index_map_to_hits():
    citations = CITATIONS + [dict(CITATIONS[0]), dict(CITATIONS[0])]
    result = verify_answer("见 [资料3]。", TOOL_RESULT, citations, HITS, "handbook_qa")
    assert not result["pass"], "引用编号超出 hits 长度仍应拦下"


def test_policy_year_and_structural_numbers_exempt():
    answer = "2026 年修订版规定，附件 1/2/3 第三条执行本口径。"
    result = verify_answer(answer, {"ok": True, "data": {}}, [], [], "sutuo_rules")
    assert result["pass"], result["problems"]


def test_list_markers_not_counted_as_business_numbers():
    answer = "1. 先看级别；2. 再看奖项。"
    result = verify_answer(answer, {"ok": True, "data": {}}, [], [], "policy_guidance")
    assert result["pass"], result["problems"]


def test_conclusion_mismatch_blocked():
    tool_result = {"ok": True, "data": {"strict_ok": False, "total_gap": 1.5}}
    result = verify_answer("三个模块都已达标。", tool_result, [], [], "sutuo_diagnosis")
    assert not result["pass"]
    assert any("达标" in problem for problem in result["problems"])


def test_conclusion_consistent_passes():
    tool_result = {"ok": True, "data": {"strict_ok": False, "total_gap": 1.5}}
    result = verify_answer("还未达标，还差 1.5 学分。", tool_result, [], [], "sutuo_diagnosis")
    assert result["pass"], result["problems"]


def test_empty_answer_fails():
    result = verify_answer("   ", TOOL_RESULT, [], HITS, "sutuo_calc")
    assert not result["pass"]
    assert "回答为空" in result["problems"]


def test_returns_intent_and_checked_numbers():
    result = verify_answer("本次可记 7 学分。", TOOL_RESULT, [], HITS, "sutuo_calc")
    assert result["intent"] == "sutuo_calc"
    assert "7" in result["checked_numbers"]
