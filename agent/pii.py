# -*- coding: utf-8 -*-
"""PII 最小化（task-23 / R-B2 P2-4）：送给大模型的提示词只保留必要信息。

原则：
1. 姓名、学号、教师工号、用户名、手机号、邮箱、密码等**不进入任何 LLM 提示**；
2. 需要跨轮/跨提示保持一致性时用**确定性匿名 id**（sha256 前 8 位），
   同一输入永远得到同一别名，模型仍能区分"同一个学生/老师"；
3. 工具结果（tool_result）仍用真实业务 id 参与计算与落库（agent_runs/tool_audit），
   只在拼 LLM 提示前调用 scrub_payload / scrub_text 脱敏；
4. 用户可见的模板回答不变（用户看自己的姓名学号是合理的，不算外发）。

用法：
    from agent.pii import student_brief, scrub_payload, scrub_text, collect_terms
    student_desc = student_brief(student)                 # 专业/年级/匿名 id
    tool_block = scrub_payload(tool_result)               # dict 递归脱敏
    history_text = scrub_text(raw_history, terms=terms)   # 文本替换 + 模式兜底
"""
from __future__ import annotations

import hashlib
import re
from typing import Any, Iterable

ANON_PREFIX = "anon-"
NAME_MASK = "已脱敏"

# 这些字段名一律脱敏：姓名字段整体打码，id 字段替换成匿名 id。
#
# **不要放回泛化的 "name"**：它同时是大量业务字段的键名——素拓条目名、
# 课程名、竞赛名称、模块名、奖项名、文件材料名。一旦把 "name" 当成姓名，
# 送给模型的工具结果里会出现"已脱敏 ｜ 已脱敏 ｜ 2.5 分"这种无法回答的内容，
# 而在线回答真正会暴露的是这几个**明确的姓名键**。业务类 name 走容器白名单
# （见 _PERSON_CONTAINERS）：只有装在 student / teacher / user 这类"人"容器里的
# name 才按姓名打码，其余位置（条目、课程、比赛……）原样保留。
_NAME_KEYS = {
    "student_name", "teacher_name", "display_name", "username", "user_name",
    "real_name", "nickname",
}

# 装"人/账号"的容器键：只有这些容器里的 "name" 才按姓名打码。
# 像 students / teachers 这样的列表容器，其元素仍按元素自身的键处理，
# 因此容器内对象只要有 student_id / teacher_id 也会被 _ID_KEYS 命中。
_PERSON_CONTAINERS = {
    "student", "teacher", "user", "owner", "author", "reviewer", "advisor",
    "member", "account", "person", "profile", "applicant", "creator", "actor",
}
_ID_KEYS = {
    "student_id", "teacher_id", "user_id", "student_no", "teacher_no", "id_number",
    "phone", "mobile", "email", "password", "password_hash", "session_id",
}
_SENSITIVE_KEYS = _NAME_KEYS | _ID_KEYS

# 文本兜底模式：8~12 位纯数字（8/9/10 位学号或纯数字工号、11 位手机号）、
# T 开头的教师工号、邮箱。只用于 LLM 提示脱敏，不影响正常小数/分值
#（业务分值/学分都是 1~6 位以内的数字，不会被误伤）。
_PATTERNS = (
    re.compile(r"(?<![0-9])\d{8,12}(?![0-9])"),
    re.compile(r"(?<![A-Za-z0-9])T\d{6,}(?!\d)"),
    re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
)
_MAX_DEPTH = 8


def anonymize_id(value: Any) -> str:
    """稳定的匿名 id：同一输入永远同一别名，不可反查。"""
    raw = str(value if value is not None else "").strip()
    if not raw:
        return ""
    digest = hashlib.sha256(("campus-agent-pii:" + raw).encode("utf-8")).hexdigest()
    return ANON_PREFIX + digest[:8]


def _scrub_scalar(key: str, value: Any) -> Any:
    if value in (None, ""):
        return value
    if key in _NAME_KEYS:
        return NAME_MASK
    if key in _ID_KEYS:
        return anonymize_id(value)
    return value


def scrub_payload(value: Any, _depth: int = 0, _parent: str = "") -> Any:
    """递归脱敏 dict/list；只改敏感字段，其余数字/文本原样保留（计算口径不变）。

    "name" 的处理（本轮修正）：
        它既是姓名键，也是条目名/课程名/竞赛名的键名。只在**人/账号容器**里
        （student / teacher / user / owner …）才按姓名打码；其余位置原样保留。
        旧实现把 "name" 一律打成"已脱敏"，于是送给模型的工具结果变成
        "已脱敏 ｜ 已脱敏 ｜ 2.5 分"，模型只能含糊其辞，在线回答开始出现
        "该条目已脱敏"这种对用户无意义的字眼。
    """
    if _depth > _MAX_DEPTH:
        return "（数据层级过深，已省略）"
    if isinstance(value, dict):
        cleaned: dict = {}
        for key, item in value.items():
            is_person_name = key == "name" and _parent in _PERSON_CONTAINERS
            if (key in _SENSITIVE_KEYS or is_person_name) and not isinstance(item, (dict, list, tuple)):
                cleaned[key] = NAME_MASK if is_person_name else _scrub_scalar(key, item)
                continue
            cleaned[key] = scrub_payload(item, _depth + 1, str(key))
        return cleaned
    if isinstance(value, (list, tuple)):
        return [scrub_payload(item, _depth + 1, _parent) for item in value]
    return value


def scrub_text(value: Any, terms: Iterable[Any] | None = None) -> str:
    """文本脱敏：先按调用方给的真实姓名/学号/工号替换，再用模式兜底。"""
    text = "" if value is None else str(value)
    for term in terms or ():
        needle = str(term or "").strip()
        if len(needle) < 2:
            continue
        text = text.replace(needle, anonymize_id(needle))
    for pattern in _PATTERNS:
        text = pattern.sub(lambda match: anonymize_id(match.group(0)), text)
    return text


def collect_terms(*records: dict | None, extra: Iterable[Any] | None = None) -> list[str]:
    """从学生/教师记录里收集需要替换的原始 PII 词（姓名、学号、工号、用户名）。"""
    terms: list[str] = []
    for record in records:
        if not isinstance(record, dict):
            continue
        for key in ("name", "student_name", "teacher_name", "student_id", "teacher_id",
                    "username", "user_id", "phone", "mobile", "email"):
            value = record.get(key)
            if value not in (None, ""):
                terms.append(str(value))
    for value in extra or ():
        if value not in (None, ""):
            terms.append(str(value))
    # 去重且保持稳定顺序
    seen: set[str] = set()
    unique: list[str] = []
    for term in terms:
        if term not in seen:
            seen.add(term)
            unique.append(term)
    return unique


def student_brief(student: dict | None) -> str:
    """学生登录态的 LLM 描述：只给专业/年级/匿名 id，不送姓名与学号。"""
    if not isinstance(student, dict) or not student:
        return "未登录"
    major = str(student.get("major") or "").strip() or "专业未知"
    grade = student.get("grade")
    grade_text = (str(grade) + " 级") if grade not in (None, "") else "年级未知"
    identity = student.get("student_id") or student.get("id") or student.get("name") or "student"
    return "专业：" + major + "｜年级：" + grade_text + "｜匿名标识：" + anonymize_id(identity)


def teacher_brief(teacher_id: str = "") -> str:
    """教师登录态的 LLM 描述：只给角色与匿名 id，不送姓名与工号。"""
    if not str(teacher_id or "").strip():
        return "教师身份：未登录"
    return "教师身份：已登录｜匿名标识：" + anonymize_id(teacher_id)


__all__ = [
    "anonymize_id",
    "collect_terms",
    "scrub_payload",
    "scrub_text",
    "student_brief",
    "teacher_brief",
    "NAME_MASK",
    "ANON_PREFIX",
]
