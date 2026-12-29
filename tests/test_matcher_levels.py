# -*- coding: utf-8 -*-
"""条目解析器的口径回归：级别词不能误判、学生干部参数不能瞎猜。

这两类问题都会静默算错分：
  * 级别误判：把"校园活动"判成校级、把"广东省赛区"判成地理区级，分值直接错档；
  * 参数瞎猜：不给职务档位/考核结果也能算出 0.6 分，等于系统替学生编了申报内容。
"""
from __future__ import annotations

import pytest

from tools import sutuo_matcher as m


@pytest.mark.parametrize("text,expected", [
    ("校园活动加多少分", ""),
    ("读书笔记被学校挂网了", ""),
    ("广东省赛区比赛二等奖", "省级"),
    ("华南赛区比赛一等奖", "地理区级"),
    ("大区赛一等奖", "地理区级"),
    ("校内选拔赛", "校级"),
    ("校级学生会主席", "校级"),
    ("学院里的活动", "院级"),
    ("国家级一等奖", "国家级"),
    ("国际级金奖", "国家（际）级"),
    ("市赛二等奖", "市级"),
    ("厅级奖", "市厅级"),
])
def test_extract_level_needs_context(text, expected):
    assert m.extract_level(text) == expected


def test_campus_activity_is_not_school_level():
    """「校园活动」里的"校"不是级别词：判成校级会让分值错档。"""
    assert m.extract_level("校园活动加多少分") != "校级"
    guess = m.guess_calc("校园活动加多少分")
    # 认不出条目时宁可返回 None（交给上层追问），也不要硬套一个校级条目
    assert guess is None or guess["item_id"] not in (
        "academic_discipline_general", "arts_other_competition"
    )


def test_guangdong_division_is_provincial():
    """「广东省赛区」是省级赛场，不是大区级（地理区级）。"""
    guess = m.guess_calc("广东省赛区比赛二等奖")
    assert guess is not None
    assert guess["params"].get("level") == "省级"


def test_cadre_grade_missing_when_unknown():
    """认不出职务层级时不能默认院级C。"""
    guess = m.guess_calc("我是学生干部能加几分")
    assert guess is not None and guess["item_id"] == "practice_cadre"
    assert "grade" not in guess["params"]
    assert "appraisal" not in guess["params"]
    # 两个槽位都进必填追问，而不是硬算一个分
    assert set(guess["missing"]) == {"grade", "appraisal"}


def test_cadre_appraisal_not_defaulted():
    """申报里没写考核结果时，不得默认"称职"。"""
    guess = m.guess_calc("担任班级学习委员")
    assert guess is not None and guess["item_id"] == "practice_cadre"
    assert guess["params"].get("grade") == "院级D"
    assert "appraisal" not in guess["params"]
    assert guess["missing"] == ["appraisal"]


def test_cadre_params_accepted_when_stated():
    guess = m.guess_calc("校级学生会主席，考核优秀")
    assert guess is not None
    assert guess["params"]["grade"] == "校级A"
    assert guess["params"]["appraisal"] == "优秀"
    assert guess["missing"] == []


def test_describe_item_reads_coefficients_from_rules():
    """提示词里的团队系数/作者折算必须来自规则库，不是硬编码。"""
    from tools import sutuo_tool

    text = m.describe_item("academic_top_competition")
    team = sutuo_tool.TEAM
    assert "负责人" + format(float(team["负责人"]), "g") in text
    assert "核心成员" + format(float(team["核心成员"]), "g") in text
    assert "1/核心成员0.75" not in text or float(team["核心成员"]) == 0.75

    paper = m.describe_item("academic_paper_core")
    share = sutuo_tool.SHARE
    assert str(int(share["max_rank"])) in paper
    assert format(float(share["floor"]), "g") in paper

