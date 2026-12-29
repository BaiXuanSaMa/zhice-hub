# -*- coding: utf-8 -*-
"""回答逐句校验（v2 契约 3.3）：数字、引用、结论三类硬规则。

硬规则（失败时 graph.node_reflect 先严格重写一次，仍失败回退模板并追加"待核实"）：
1. 答案里的业务数字必须能在 tool_result 或 hits.text 里找到；
2. [资料N] 必须 <= citations 长度，且能对应到 hits；
3. 结论词必须与 tool_result.data 的 verdict / strict_ok 一致。

号码抽取刻意做了两处收敛，避免把模板里的结构序号误判成幻觉：
- 制度版本年份（2016/2024/2025/2026）是引用年份，不算业务数字；
- 单个数字只有带"分/学分/%/元/项/次/周/天"等单位时才当业务数字，
  这样"附件 1/2/3"、列表序号 "1." 不会被误报。
"""
from __future__ import annotations

import json
import re
from typing import Any

from policy.retrieval import tokenize

# 制度版本年份：出现在引用里是正常的，不要求工具结果里也有
_POLICY_YEARS = {"2013", "2016", "2020", "2021", "2023", "2024", "2025", "2026"}

_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
_CITATION_RE = re.compile(r"\[资料\s*(\d+)\]")
_LIST_MARKER_RE = re.compile(r"^\s*\d+[.、)]\s*", re.MULTILINE)
_UNIT_AFTER_RE = re.compile(
    r"\s*(?:分|学分|%|％|元|倍|项|次|周|天|小时|名|人|门|年|个月|个工作日|工作日|篇|条)"
)

# 结论词表：工具结果给出明确结论时，答案不能反着说
_POSITIVE_PHRASES = ("已达标", "已经达标", "达到要求", "已经满足", "全部达标", "符合要求")
_NEGATIVE_PHRASES = ("未达标", "没有达标", "还差", "未满足", "不符合要求", "尚未达标")


def _tool_data(tool_result: dict | None) -> dict:
    if not isinstance(tool_result, dict):
        return {}
    data = tool_result.get("data")
    return data if isinstance(data, dict) else {}


def _fact_text(tool_result: dict | None, citations: list[dict] | None, hits: list[dict] | None) -> str:
    parts: list[str] = []
    try:
        parts.append(json.dumps(tool_result or {}, ensure_ascii=False, default=str))
    except (TypeError, ValueError):
        parts.append(str(tool_result or {}))
    for hit in hits or []:
        parts.append(str((hit or {}).get("text") or ""))
        parts.append(str((hit or {}).get("snippet") or ""))
        parts.append(str((hit or {}).get("heading_path") or ""))
    for citation in citations or []:
        parts.append(str((citation or {}).get("snippet") or ""))
        parts.append(str((citation or {}).get("heading") or ""))
        parts.append(str((citation or {}).get("source") or ""))
    return "\n".join(part for part in parts if part)


def _canonical_number(raw: str) -> str:
    """把 2 / 2.0 / 2.00 归一成同一个数，避免格式差异造成误报。"""
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return raw
    if abs(value - round(value)) < 1e-9:
        return str(int(round(value)))
    return "%g" % value


def _fact_numbers(fact_text: str) -> set[str]:
    return {_canonical_number(raw) for raw in _NUMBER_RE.findall(fact_text)}


def _answer_numbers(answer: str) -> list[str]:
    """抽取答案里的"业务数字"（见模块 docstring 的两处收敛）。"""
    text = _CITATION_RE.sub(" ", answer or "")
    text = _LIST_MARKER_RE.sub(" ", text)
    numbers: list[str] = []
    for match in _NUMBER_RE.finditer(text):
        raw = match.group(0)
        if raw in _POLICY_YEARS:
            continue
        seconds = len(raw.replace(".", ""))
        if seconds >= 2 or "." in raw:
            numbers.append(raw)
            continue
        tail = text[match.end():match.end() + 6]
        if _UNIT_AFTER_RE.match(tail):
            numbers.append(raw)
    unique: list[str] = []
    for raw in numbers:
        if raw not in unique:
            unique.append(raw)
    return unique


def _verdict_flags(tool_result: dict | None) -> dict:
    data = _tool_data(tool_result)
    flags: dict[str, Any] = {}
    if isinstance(data.get("verdict"), str):
        flags["verdict"] = data["verdict"]
    for key in ("strict_ok", "cross_ok", "ok", "found", "eligible"):
        if isinstance(data.get(key), bool):
            flags[key] = data[key]
    return flags


def _conclusion_problems(answer: str, tool_result: dict | None) -> list[str]:
    flags = _verdict_flags(tool_result)
    text = answer or ""
    problems: list[str] = []
    strict = flags.get("strict_ok")
    if strict is False:
        if any(phrase in text for phrase in _POSITIVE_PHRASES):
            problems.append("工具结果显示未严格达标，但回答给出了达标结论")
    elif strict is True:
        if any(phrase in text for phrase in _NEGATIVE_PHRASES):
            problems.append("工具结果显示已达标，但回答给出了未达标/还差结论")
    verdict = str(flags.get("verdict") or "")
    if "不通过" in verdict or "驳回" in verdict or "未通过" in verdict:
        if any(phrase in text for phrase in _POSITIVE_PHRASES):
            problems.append("工具结论为不通过，但回答给出了通过/达标结论")
    return problems


def verify_answer(answer: str, tool_result: dict, citations: list[dict],
                  hits: list[dict], intent: str) -> dict:
    """硬规则校验；返回契约 3.3 的结构。"""
    answer = answer or ""
    citations = citations or []
    hits = hits or []
    problems: list[str] = []

    if not answer.strip():
        problems.append("回答为空")

    fact_text = _fact_text(tool_result, citations, hits)
    fact_numbers = _fact_numbers(fact_text)
    unsupported_numbers = [
        raw for raw in _answer_numbers(answer) if _canonical_number(raw) not in fact_numbers
    ]
    if unsupported_numbers:
        problems.append("答案数字无法在工具结果/条款原文中找到：" + "、".join(unsupported_numbers[:5]))

    unsupported_citations: list[int] = []
    for match in _CITATION_RE.finditer(answer):
        index = int(match.group(1))
        if index < 1 or index > len(citations):
            unsupported_citations.append(index)
            continue
        if hits and index > len(hits):
            unsupported_citations.append(index)
    if unsupported_citations:
        problems.append("引用编号超出范围：" + "、".join("[资料" + str(index) + "]" for index in unsupported_citations[:5]))

    problems.extend(_conclusion_problems(answer, tool_result))

    notes: list[str] = []
    if not problems:
        if fact_numbers:
            notes.append("数字均可回查（工具结果/条款原文）")
        if citations:
            notes.append("引用编号均在引用列表范围内")
    return {
        "pass": not problems,
        "problems": problems,
        "notes": notes,
        "unsupported_numbers": unsupported_numbers,
        "unsupported_citations": sorted(set(unsupported_citations)),
        "intent": intent,
        "checked_numbers": _answer_numbers(answer),
    }
