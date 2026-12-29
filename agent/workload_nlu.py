# -*- coding: utf-8 -*-
"""教师工作量问句解析（B2）：把自然语言问题解析成 workload_tool 可消费的参数。

为什么不用大模型：教师工作量是数字口径问题，路由与参数必须可复现、可离线。
本模块只做"确定性别名映射 + 槽位抽取"，模型在线时只在 graph 里负责润色措辞，
不参与算分（与 sutuo_calc 的"规则优先"原则一致）。

解析结果：
  {"mode": "summary" | "calc" | "rules" | "unknown",
   "teacher_id": ..., "year": ...,
   "category": 汇总筛选类别或 None,
   "payload": calc_project 的入参（calc 模式）,
   "calc": {"ok", "result", "tried"},   # calc 模式的实际计算结果
   "topics": [...],                     # rules 模式要解释的规则主题
   "reason": "解析依据"}
"""
from __future__ import annotations

import datetime as _dt
import re
from typing import Any

from tools import workload_tool

# 教师工号前面的汉字在 Python re 里也算 \w，不能用 \b，否则"我是T9900002"匹配不到
TEACHER_ID_RE = re.compile(r"(?<![A-Za-z0-9])T\d{6,}(?!\d)")
# 年份必须带"年"，否则 T9900002 里的 2026 会被当成统计年度
YEAR_RE = re.compile(r"(?<!\d)(20\d{2})\s*年")
RANK_RE = re.compile(r"第\s*(\d+)\s*名")
SERVICE_YEARS_RE = re.compile(r"([0-9]+|[一二两三四五六七八九十]+)\s*年")

# 级别别名 -> 分值表里的规范写法
_LEVEL_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("国家（际）级", ("国家（际）级", "国家际级", "国际级", "国赛", "国家级")),
    ("地理区级", ("地理区级", "区域赛", "地区级")),
    ("省级", ("省级", "省赛", "省部级")),
    ("市厅级", ("市厅级", "市赛", "厅级", "市级")),
    ("校级", ("校级", "校赛", "学校级")),
    ("院级", ("院级", "院赛")),
)

# 奖项别名：命中后统一成表格里的写法（各表自己的别名由 workload_tool 再归一）
_AWARD_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("特等奖（金奖）", ("特等奖（金奖）", "特等奖(金奖)")),
    ("一等奖（银奖）", ("一等奖（银奖）", "一等奖(银奖)")),
    ("二等奖（铜奖）", ("二等奖（铜奖）", "二等奖(铜奖)")),
    ("特等奖", ("特等奖",)),
    ("金奖", ("金奖",)),
    ("银奖", ("银奖",)),
    ("铜奖", ("铜奖",)),
    ("一等奖", ("一等奖",)),
    ("二等奖", ("二等奖",)),
    ("三等奖", ("三等奖",)),
    ("优秀奖", ("优秀奖",)),
    ("第一顺位奖", ("第一顺位奖", "第一顺位")),
    ("第二顺位奖", ("第二顺位奖", "第二顺位")),
    ("第三顺位奖", ("第三顺位奖", "第三顺位")),
    ("第四顺位奖", ("第四顺位奖", "第四顺位")),
    ("第五顺位奖", ("第五顺位奖", "第五顺位")),
    ("第六顺位及其他奖", ("第六顺位",)),
)

_TEAM_LEVEL_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("国家级重点团队", ("国家级重点团队", "国家级团队", "国重团队")),
    ("省级重点团队", ("省级重点团队", "省级团队", "省重团队")),
    ("校级重点团队", ("校级重点团队", "校级团队", "校重团队")),
)

# 规则说明主题：顺序按"越具体越先"，命中关键词即返回
_RULE_TOPICS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("share", ("占比", "比例", "分配", "合计", "40%", "第一指导教师", "几位教师", "多人")),
    ("cap", ("最多", "几项", "上限", "4项", "4 项", "四项", "不超过 4")),
    ("dedupe", ("重复", "同一作品", "多级", "累加", "去重", "最高级别")),
    ("money", ("元", "奖励", "预算", "钱", "经费", "金额")),
    ("special", ("重点团队", "学生组织", "社团", "社会实践", "艺术团", "指导教师聘书")),
    ("overview", ("工作量", "计算办法", "怎么算", "哪些", "类别", "高质量", "一般性", "办法")),
)

_SUMMARY_HINTS = ("汇总", "统计", "合计", "总工作量", "年度工作量", "业绩")
_SELF_HINTS = ("我的", "本人", "我", "自己")
_INDEPENDENT_HINTS = ("工作量", "指导工作量", "指导项目", "分值")


def _history_text(history: list[dict] | None, limit: int = 4) -> str:
    if not history:
        return ""
    texts = [str(item.get("content") or "") for item in history if item.get("role") == "user"]
    return " ".join(texts[-limit:])


def current_year() -> int:
    """当前自然年：无年份问"今年工作量"时优先用它。"""
    return _dt.date.today().year


def latest_seed_year() -> int:
    """没有说年份时的默认统计年度：种子数据里最新的年份（演示友好）。"""
    years: list[int] = []
    for project in workload_tool.load_projects():
        value = project.get("year")
        try:
            years.append(int(value))
        except (TypeError, ValueError):
            continue
    return max(years) if years else _dt.date.today().year


def _detect_level(query: str) -> str | None:
    """返回问句里实际出现的级别写法，交给 workload_tool 按目标表再归一。

    例：问句写"国家级"就返回"国家级"（T1 认），不要提前改写成"国家（际）级"
    （T6/T9 的写法），否则级别与表对不上。
    """
    for _canonical, aliases in _LEVEL_ALIASES:
        for alias in aliases:
            if alias in query:
                return alias
    return None


def _detect_award(query: str) -> str | None:
    for _canonical, aliases in _AWARD_ALIASES:
        for alias in aliases:
            if alias in query:
                return alias
    return None


def _detect_rank(query: str) -> int | None:
    match = RANK_RE.search(query)
    return int(match.group(1)) if match else None


def _detect_team_level(query: str) -> str | None:
    for canonical, aliases in _TEAM_LEVEL_ALIASES:
        if any(alias in query for alias in aliases):
            return canonical
    return None


_CN_DIGITS = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
               "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def _cn_number(text: str) -> int | None:
    text = (text or "").strip()
    if not text:
        return None
    if text.isdigit():
        return int(text)
    if text in _CN_DIGITS:
        return _CN_DIGITS[text]
    if "十" in text:  # 十二 / 二十 这类简单组合
        head, _, tail = text.partition("十")
        tens = _CN_DIGITS.get(head or "一", 1)
        ones = _CN_DIGITS.get(tail, 0) if tail else 0
        return tens * 10 + ones
    return None


def _detect_service_years(query: str) -> int | None:
    if "年" not in query:
        return None
    match = SERVICE_YEARS_RE.search(query)
    if not match:
        return None
    years = _cn_number(match.group(1))
    return years if years is not None and 1 <= years <= 10 else None


def _detect_competition(query: str) -> dict | None:
    """竞争类型识别：返回 {competition_type, subcategory?, special_type?, team_level?}。"""
    lowered = query.lower()
    if "专项" in query and "挑战杯" in query:
        return {"competition_type": "challenge_cup_special"}
    if "大挑" in query or "课外学术科技" in query:
        return {"competition_type": "top_competition", "subcategory": "挑战杯大挑"}
    if "小挑" in query or "创业计划" in query:
        return {"competition_type": "top_competition", "subcategory": "挑战杯小挑"}
    if any(word in query for word in ("创新大赛", "互联网+", "职业规划", "三大赛", "创新竞赛")):
        return {"competition_type": "top_competition", "subcategory": "中国国际大学生创新大赛"}
    if "攀登" in query:
        return {"competition_type": "dachuang", "subcategory": "攀登计划"}
    if "大创" in query or "创新训练" in query or "创新创业训练" in query:
        if any(word in query for word in ("校级", "学校级")):
            return {"competition_type": "school_dachuang"}
        return {"competition_type": "dachuang", "subcategory": "大创计划项目"}
    if "社会实践" in query or "三下乡" in query:
        return {
            "competition_type": "social_practice",
            "special_type": "social_practice_team",
            "team_level": _detect_team_level(query),
        }
    if any(word in query for word in ("学生组织", "社团", "艺术团")):
        return {"competition_type": "student_org", "special_type": "student_org"}
    if any(word in query for word in ("艺术", "体育", "田径", "声乐", "舞蹈", "摄影", "美术")):
        return {"competition_type": "arts_sports"}
    if any(word in query for word in ("一般性学科", "一般学科", "一般竞赛")):
        return {"competition_type": "general_discipline"}
    if any(word in query for word in ("学科专业", "学科竞赛", "专业竞赛", "数学建模", "程序设计", "建模", "电子设计", "机器人")):
        return {"competition_type": "high_discipline"}
    if "挑战杯" in query or "挑战赛" in query:
        return {"competition_type": "top_competition"}
    return None


def _category_candidates(competition: dict | None, level: str | None) -> list[str]:
    ctype = (competition or {}).get("competition_type")
    if ctype == "top_competition":
        return ["high_breakthrough", "high_excellent"]
    if ctype in ("challenge_cup_special", "high_discipline", "arts_sports", "dachuang"):
        return ["high_excellent"]
    if ctype in ("general_discipline", "school_dachuang"):
        return ["general"]
    if ctype in ("social_practice", "student_org"):
        return ["high_excellent"]
    # 没识别出类型：按级别猜，再逐类兜底
    if level in ("校级", "院级", "市厅级", "地理区级"):
        return ["general", "high_excellent", "high_breakthrough"]
    return ["high_breakthrough", "high_excellent", "general"]


def _calc_with_fallback(payload: dict, categories: list[str]) -> dict:
    """按候选类别依次试算；workload_tool 报错里带 category= 时会顺藤摸瓜重试。"""
    tried: list[dict] = []
    queue = list(categories)
    while queue:
        category = queue.pop(0)
        result = workload_tool.calc_project({**payload, "category": category})
        tried.append({"category": category, "ok": bool(result.get("ok")), "error": result.get("error")})
        if result.get("ok"):
            return {"ok": True, "result": result, "tried": tried}
        hint = re.search(r"category=([a-z_]+)", str(result.get("error") or ""))
        if hint and hint.group(1) not in [item["category"] for item in tried]:
            queue.insert(0, hint.group(1))
    last = tried[-1] if tried else {"category": "", "ok": False, "error": "无法解析分值"}
    return {"ok": False, "result": last, "tried": tried}


def detect_topics(query: str) -> list[str]:
    lowered = query.lower()
    topics: list[str] = []
    for topic, keywords in _RULE_TOPICS:
        if any(keyword in lowered for keyword in keywords):
            topics.append(topic)
    if not topics and "工作量" in query:
        topics.append("overview")
    return topics


def _summary_category(query: str) -> str | None:
    if "突破性" in query:
        return "high_breakthrough"
    if "高质量优秀" in query or ("优秀成果" in query and "高质量" in query):
        return "high_excellent"
    if "一般性" in query:
        return "general"
    if "高质量" in query:
        return "high_excellent"
    return None


def _build_payload(competition: dict, level: str | None, award: str | None,
                   rank: int | None, query: str) -> dict:
    payload: dict[str, Any] = {"competition_type": competition.get("competition_type")}
    if competition.get("subcategory"):
        payload["subcategory"] = competition["subcategory"]
    if competition.get("special_type"):
        payload["special_type"] = competition["special_type"]
        if competition.get("team_level"):
            payload["team_level"] = competition["team_level"]
        if competition["special_type"] == "student_org":
            payload["service_years"] = _detect_service_years(query) or 1
            payload["competition_type"] = "student_org"
        elif competition["special_type"] == "social_practice_team":
            payload["competition_type"] = "social_practice"
    if level:
        payload["level"] = level
    if competition.get("competition_type") == "arts_sports":
        if rank is None:
            rank = _detect_rank(query)
        if rank is not None:
            payload["rank"] = rank
            payload["award"] = "第" + str(rank) + "名"
    elif award:
        payload["award"] = award
    ctype = competition.get("competition_type")
    if ctype == "challenge_cup_special" and level is None:
        payload["level"] = "国家级"
    if ctype == "dachuang" and level is None:
        payload["level"] = "省级"
    if ctype == "dachuang":
        payload["result_status"] = "finished"
    if ctype == "school_dachuang":
        payload["level"] = "校级"
        payload["result_status"] = "finished"
    return payload


def parse(query: str, teacher_id: str = "", history: list[dict] | None = None) -> dict:
    """解析教师工作量问句；history 用于多轮（"那 2025 年呢"）。

    ⚠️ 返回值里的 teacher_id 只是"用户**想**查谁"的解析结果，**不是授权结论**。
    它可能来自问句正文或对话历史（任何用户都能自己敲一个工号），
    所以调用方**必须**把它交给 api/scope.check_workload_teacher 判定后才能查库；
    绝不能拿它直接当查询目标——这正是本轮 P0 越权的成因
    （原 tools_registry._execute_teacher_workload 直接采信了入参里的工号）。
    """
    q = (query or "").strip()
    history_text = _history_text(history)
    context = (q + " " + history_text).strip()
    if not q:
        return {"mode": "unknown", "reason": "空问题", "topics": ["overview"]}

    # 工号来源：本轮问句 > 历史对话 > 登录态。
    # 前两者都来自用户可写的内容（= 不可信），只用来判断"他想问谁"；
    # 真正查库的工号由调用方过 api/scope 判定后决定（见本函数 docstring）。
    explicit_tid = TEACHER_ID_RE.search(q)
    history_tid = TEACHER_ID_RE.search(history_text)
    tid_match = explicit_tid or history_tid
    resolved_teacher = tid_match.group(0) if tid_match else (teacher_id or "")

    year_match = YEAR_RE.search(q) or YEAR_RE.search(history_text)
    year = int(year_match.group(1)) if year_match else None
    # "今年 / 本年度" 这类相对年份：无具体年份时用当前自然年（task-23）
    this_year_hint = ("今年" in q) or ("本年度" in q) or ("当前年度" in q)
    if year is None and this_year_hint:
        year = current_year()

    competition = _detect_competition(q)
    level = _detect_level(q)
    award = _detect_award(q)
    rank = _detect_rank(q)
    topics = detect_topics(q)

    special_type = (competition or {}).get("special_type")
    special_team_level = (competition or {}).get("team_level")
    # 社会实践没给"重点团队"级别时，问"多级获奖怎么算"是在问口径，按 rules 处理；
    # 给了级别（校级/省级/国家级重点团队）才算单项分值。
    special_calc = special_type == "student_org" or (special_type == "social_practice_team" and special_team_level)
    calc_signal = bool(
        (level and award)
        or special_calc
        or (competition and competition.get("competition_type") == "arts_sports" and rank)
        or (competition and competition.get("competition_type") in ("dachuang", "school_dachuang")
            and any(word in q for word in ("结题", "结项", "工作量")))
    )
    summary_signal = bool(
        ("工作量" in q or "指导项目" in q)
        and (
            any(word in q for word in _SUMMARY_HINTS)
            or (any(word in q for word in _SELF_HINTS) and not calc_signal)
        )
        and not (level and award)
    )
    # "T9900001 2024 年指导工作量" 没有"我的"，但有教师工号 + 工作量 → 也是汇总
    if not summary_signal and "工作量" in q and tid_match and not (level or award):
        summary_signal = True
    # 多轮："那 2025 年呢" 本身不含"工作量"，但上一轮在查工作量 → 继续年度汇总
    history_workload = "工作量" in history_text
    if not summary_signal and history_workload and not calc_signal and (year or tid_match):
        summary_signal = True
    # 教师已登录 + 问"今年/年度工作量"这类汇总（没有规则主题词）→ 汇总
    if (
        not summary_signal and not calc_signal and "工作量" in q and resolved_teacher
        and not (level or award) and set(topics or []) <= {"overview"}
        and (year is not None or this_year_hint or "年度" in q)
    ):
        summary_signal = True

    if calc_signal:
        if competition is None:
            competition = {"competition_type": "top_competition"}
        payload = _build_payload(competition, level, award, rank, q)
        categories = _category_candidates(competition, level)
        calc = _calc_with_fallback(payload, categories)
        return {
            "mode": "calc",
            "teacher_id": resolved_teacher,
            "year": year,
            "year_explicit": bool(year_match),
            "payload": payload,
            "categories": categories,
            "calc": calc,
            "topics": topics,
            "reason": "命中工作量分值计算特征",
        }

    if summary_signal:
        return {
            "mode": "summary",
            "teacher_id": resolved_teacher,
            "year": year or current_year(),
            "year_explicit": bool(year_match),
            "category": _summary_category(q),
            "payload": {},
            "topics": topics,
            "reason": "命中教师工作量汇总特征",
        }

    if topics:
        return {
            "mode": "rules",
            "teacher_id": resolved_teacher,
            "year": year,
            "year_explicit": bool(year_match),
            "payload": {},
            "topics": topics,
            "reason": "命中工作量规则说明特征",
        }

    return {
        "mode": "unknown",
        "teacher_id": resolved_teacher,
        "year": year,
        "year_explicit": bool(year_match),
        "payload": {},
        "topics": ["overview"],
        "reason": "未识别出工作量计算/汇总/规则意图，返回计算口径总览",
    }


__all__ = ["parse", "detect_topics", "latest_seed_year"]
