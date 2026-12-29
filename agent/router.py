# -*- coding: utf-8 -*-
"""意图路由：规则兜底 + 大模型增强。

规则路由永远先跑（保证离线可用），在线时再让模型给一版结果，
模型结果合法且置信度够高就采用，否则回退规则结果。
"""
from __future__ import annotations

import re

from agent.llm import chat_json
from agent.pii import collect_terms, scrub_text, student_brief
from agent.prompts import INTENTS, INTENT_ORDER, ROUTER_PROMPT
from config import branding
from tools import sutuo_matcher, sutuo_reference

# 规则里的"强特征"：命中就直接定意图，不再看其它关键词。
# 注意：这里曾经只有"多少分/能加"，"我能拿多少素拓分"落不进算分分支，
# 被第 3 条规则吞成"个人诊断"，未登录就回一句"请先登录"——算分本身不需要登录。
_CALC_HINTS = [
    "加多少", "加几分", "算多少", "多少分", "能加", "计分", "换算", "算什么",
    "多少素拓分", "能拿多少", "能拿几分", "拿多少分", "能得多少", "得多少分",
    "算几分", "几分", "值多少分", "折算多少", "算分", "怎么算", "怎么折算",
]
_ITEM_HINTS = [
    "竞赛", "比赛", "大赛", "讲座", "献血", "志愿", "干部", "论文", "培训", "社团",
    "读书", "读后感", "心得", "实践", "专利", "证书", "体测", "创业", "著作", "软著",
    "艺术团", "刊物", "期刊", "大创", "结项", "结题", "证书", "艺术团",
]

# "具体条目 + 级别/奖项"本身就是算分信号：学生问"挑战杯省级二等奖"时
# 常常不写"多少分"，只凭关键词会漏判。
_LEVEL_AWARD_HINTS = [
    "国家级", "省级", "市级", "校级", "院级", "市厅级", "地理区级",
    "特等奖", "一等奖", "二等奖", "三等奖", "优秀奖", "第1名", "第2名", "第一名", "第二名",
]

# 个人整体诉求（需要登录看数据）——只有这些才走诊断，
# 且必须排在"具体条目算分"之后判断，否则复合问句会被误吞。
_DIAGNOSIS_WORDS = [
    "还差", "够不够", "够了", "不够", "达标", "没修满", "怎么补", "修读计划",
    "差多少", "还缺", "缺多少", "需要修满", "修满", "补修", "预警",
]

# 新旧对比：必须同时出现"对比标记"和"被对比的对象"，否则容易把普通制度问答误判
_DIFF_MARKERS = [
    "新旧", "旧办法", "新办法", "旧版", "新版", "旧制度", "新制度",
    "以前", "原来", "过去", "去年", "变化", "改了", "改了什么",
    "区别", "差异", "对比", "修订", "废止", "调整",
]
_DIFF_TOPICS = [
    "素拓", "素质拓展", "学分", "制度", "办法", "规则", "标准", "细则", "政策",
    "竞赛", "论文", "志愿", "干部", "证书", "专利", "加分", "时长",
]

# 教师工作量（B2）：必须带"工作量/占比/分配比例"等强信号，避免把普通问答误判
_WORKLOAD_HINTS = ("工作量", "指导工作量", "分配比例", "占比", "4项", "4 项", "第一指导教师")
# 教师工作指引（B2）：办事/材料/审核/组织类强信号
_GUIDANCE_MARKERS = (
    "工作指引", "怎么组织", "如何组织", "申报材料", "材料清单", "结项材料",
    "结题材料", "审核要点", "学分审核", "组织流程", "办理流程",
)
_GUIDANCE_SUBJECTS = ("素拓", "学分", "大创", "工作量", "活动", "审核", "结题", "结项", "项目")
# 这些词说明教师在问"口径/分值怎么算"，不强制教师身份
_WORKLOAD_CALC_MARKERS = (
    "多少分", "几分", "怎么算", "计算办法", "计算口径", "占比", "比例",
    "上限", "几项", "重复", "元/分", "怎么分", "分配",
)


def _is_teacher_workload_query(q: str) -> bool:
    return any(hint in q for hint in _WORKLOAD_HINTS)


_WORKLOAD_ITEM_HINTS = (
    "学生组织", "社团", "艺术团", "重点团队", "社会实践", "大创", "竞赛", "大赛",
    "金奖", "银奖", "铜奖", "一等奖", "二等奖", "三等奖", "特等奖", "顺位奖",
    "结题", "结项",
)


def _needs_teacher_workload(q: str) -> bool:
    """汇总是"我的/某教师/年度"类问题 → 需要教师身份；问口径/单项分/特殊规则不需要。"""
    if any(word in q for word in _WORKLOAD_ITEM_HINTS):
        return False
    if any(marker in q for marker in _WORKLOAD_CALC_MARKERS):
        return False
    if "工作量" not in q and not any(hint in q for hint in ("占比", "分配比例")):
        return False
    return any(word in q for word in (
        "我的", "本人", "汇总", "统计", "合计", "总额", "年度", "年",
    )) or bool(_TEACHER_ID_HINT.search(q))


_TEACHER_ID_HINT = re.compile(r"(?<![A-Za-z0-9])T\d{6,}(?!\d)")


def _is_policy_guidance_query(q: str) -> bool:
    if any(marker in q for marker in _GUIDANCE_MARKERS):
        return any(subject in q for subject in _GUIDANCE_SUBJECTS)
    if ("结题" in q or "结项" in q) and any(word in q for word in ("材料", "流程", "怎么", "需要")):
        return True
    if ("怎么统计" in q or "统计流程" in q) and "工作量" in q:
        return True
    return False


def _is_diff(query: str) -> bool:
    if not any(m in query for m in _DIFF_MARKERS):
        return False
    return any(t in query for t in _DIFF_TOPICS) or any(h in query for h in _ITEM_HINTS)


def _score(query: str, intent: str) -> int:
    """按命中关键词的总长度打分（长词更具体）。"""
    return sum(len(k) for k in INTENTS[intent]["keywords"] if k in query)


def rule_classify(query: str, history: list[dict] | None = None) -> dict:
    q = (query or "").strip()
    if not q:
        return {"intent": "smalltalk", "confidence": 0.3, "reason": "空问题"}

    # 0) 问"你自己是谁"：作品名里带"素拓"，不先拦下会被判成素拓诊断
    if any(w in q for w in ("素拓通", branding.display_name(), "你是谁", "你叫什么", "介绍一下你")):
        return {"intent": "smalltalk", "confidence": 0.9, "reason": "询问助手身份"}

    # “修订版何时生效”“最迟何时修满”分别容易误进版本对照和个人诊断。
    contrast = any(marker in q for marker in INTENTS["sutuo_diff"]["keywords"]
                   if marker not in ("修订", "新办法", "新版", "调整"))
    if not contrast and sutuo_reference.lookup(q):
        return {"intent": "sutuo_rules", "confidence": 0.95, "reason": "命中已核实的修订办法条款"}

    # 1) 新旧制度对比：问"修订前后有什么不同"要先于单项算分判断
    if _is_diff(q):
        return {"intent": "sutuo_diff", "confidence": 0.9, "reason": "命中新旧制度对比特征"}

    # 1.4) 教师工作指引 / 教师工作量（B2）：放在算分与办事流程之前，
    #      否则"素拓活动怎么组织"会被 process_guide 吞掉、"工作量怎么算"会被 sutuo 规则吞掉。
    if _is_policy_guidance_query(q):
        return {"intent": "policy_guidance", "confidence": 0.85, "reason": "命中教师工作指引特征"}
    if _is_teacher_workload_query(q):
        return {
            "intent": "teacher_workload",
            "confidence": 0.88,
            "reason": "命中教师指导工作量特征",
            "need_teacher": _needs_teacher_workload(q),
        }

    # 1.5) 多轮补参数：上一轮在算分，这一轮只回了"我是核心成员""省级的"这类槽位词。
    #      不接住的话，短句会被下面的"极短问题"判成寒暄，用户会觉得你换了个人。
    if history and sutuo_matcher.has_slot_words(q):
        prev_user = " ".join(
            str(m.get("content", "")) for m in history if m.get("role") == "user"
        )
        if sutuo_matcher.resolve_item(prev_user)["item_id"]:
            return {"intent": "sutuo_calc", "confidence": 0.8, "reason": "承接上一轮的算分追问"}

    # 1.6) 多轮补年份/教师：上一轮在查教师工作量，这一轮只说"那 2025 年呢"。
    if history and "工作量" in " ".join(
        str(item.get("content") or "") for item in history if item.get("role") == "user"
    ):
        if re.search(r"(20\d{2})", q) or q.startswith(("那", "换", "再")) or _TEACHER_ID_HINT.search(q):
            return {
                "intent": "teacher_workload",
                "confidence": 0.82,
                "reason": "承接上一轮的教师工作量追问",
                "need_teacher": True,
            }

    # 2) 单项学分计算：提到具体活动，且（问分值 或 说清了级别/奖项）。
    #    "提到具体活动"用条目解析器判断，比维护一张关键词表可靠：
    #    学生说"挑战杯""挑战杯省级二等奖"都算，说"学生干部"就不该判成算分。
    item_signal = bool(sutuo_matcher.resolve_item(q)["item_id"]) or any(h in q for h in _ITEM_HINTS)
    if item_signal and (
        any(h in q for h in _CALC_HINTS) or any(h in q for h in _LEVEL_AWARD_HINTS)
    ):
        return {"intent": "sutuo_calc", "confidence": 0.85, "reason": "命中单项算分特征"}

    # 3) 素拓类：先看"某一项能算多少"，再看"我个人还差多少"，最后才是制度解读。
    #    顺序反了就会出现"问某项分值却要求登录"的体验事故。
    if "素拓" in q or "素质拓展" in q:
        if any(h in q for h in _CALC_HINTS) and any(h in q for h in _ITEM_HINTS):
            return {"intent": "sutuo_calc", "confidence": 0.85, "reason": "问了具体条目的分值"}
        if any(w in q for w in _DIAGNOSIS_WORDS):
            return {"intent": "sutuo_diagnosis", "confidence": 0.8, "reason": "问个人整体缺口"}
        return {"intent": "sutuo_rules", "confidence": 0.7, "reason": "素拓制度类关键词"}

    # 4) 办事流程（"怎么办"最典型）——放在学业进度前面，"挂科了怎么办"应走流程
    if any(w in q for w in ["怎么办", "怎么办理", "在哪办", "流程", "材料", "带什么", "补办", "报销", "请假", "报名", "怎么申请"]):
        return {"intent": "process_guide", "confidence": 0.78, "reason": "办事流程关键词"}

    # 5) 学业进度
    if any(w in q for w in ["毕业", "挂科", "绩点", "成绩", "还差多少学分", "学分够", "培养方案", "学位"]):
        return {"intent": "academic_progress", "confidence": 0.8, "reason": "学业进度关键词"}

    # 6) 选课
    if any(w in q for w in INTENTS["course_rules"]["keywords"]):
        return {"intent": "course_rules", "confidence": 0.75, "reason": "选课关键词"}

    # 7) 其余按关键词打分，取最高
    best_intent, best_score = "smalltalk", 0
    for intent in INTENT_ORDER:
        if intent == "smalltalk":
            continue
        s = _score(q, intent)
        if s > best_score:
            best_intent, best_score = intent, s
    if best_score >= 2:
        return {"intent": best_intent, "confidence": 0.6, "reason": "关键词打分兜底"}

    # 8) 寒暄
    if any(w in q for w in INTENTS["smalltalk"]["keywords"]) or len(q) <= 6:
        return {"intent": "smalltalk", "confidence": 0.7, "reason": "寒暄或极短问题"}

    return {"intent": "handbook_qa", "confidence": 0.35, "reason": "无法确定，默认走制度问答检索"}


def _history_text(history: list[dict], limit: int = 4) -> str:
    if not history:
        return "（无）"
    lines = []
    for msg in history[-limit:]:
        role = "学生" if msg.get("role") == "user" else "助手"
        content = str(msg.get("content", ""))[:120]
        lines.append(f"{role}：{content}")
    return "\n".join(lines)


def classify(query: str, history: list[dict] | None = None, student: dict | None = None,
             teacher: dict | None = None) -> dict:
    """返回 {intent, confidence, reason, used_llm}。

    student / teacher 只用于拼提示词，且会先做 PII 脱敏（task-23）：
    提示词里不会出现姓名、学号、教师工号。
    """
    rule = rule_classify(query, history)

    intent_lines = "\n".join(
        f"- {key}：{cfg['label']}（{cfg['desc']}）" for key, cfg in INTENTS.items()
    )
    # PII 最小化（task-23）：送模型的 query/history/用户信息都不带姓名、学号、工号
    # 学生与教师记录都收词（教师姓名不在 T 工号正则覆盖范围内，必须显式收）
    terms = collect_terms(student, teacher)
    safe_query = scrub_text(query, terms=terms)
    safe_history = scrub_text(_history_text(history or []), terms=terms)
    data = chat_json([
        {
            "role": "system",
            "content": ROUTER_PROMPT.format(
                intent_lines=intent_lines,
                student_desc=student_brief(student),
                history=safe_history,
                query=safe_query,
            ),
        },
        {"role": "user", "content": safe_query},
    ])

    # 规则高置信的算分判断不被模型推翻：
    # "有具体条目 + 问分值"是确定性信号，模型偶发把"能拿多少素拓分"判成个人诊断，
    # 那会把一个不需要登录的规则计算变成"请先登录"。
    if rule["intent"] == "sutuo_calc" and rule["confidence"] >= 0.85:
        return _with_need_teacher({**rule, "used_llm": False, "rule_only": True}, query)
    # 新增的两个意图同样不让模型推翻高置信规则：
    # "国家级创新大赛金奖多少工作量分"被模型判成 sutuo_calc 会算错口径。
    if rule["intent"] in ("teacher_workload", "policy_guidance") and rule["confidence"] >= 0.8:
        return _with_need_teacher({**rule, "used_llm": False, "rule_only": True}, query)

    if data and data.get("intent") in INTENTS:
        try:
            conf = float(data.get("confidence", 0.0))
        except (TypeError, ValueError):
            conf = 0.0
        if conf >= 0.5:
            return _with_need_teacher({
                "intent": data["intent"],
                "confidence": conf,
                "reason": str(data.get("reason", "模型路由")),
                "used_llm": True,
                "rule_intent": rule["intent"],
            }, query)

    return _with_need_teacher({**rule, "used_llm": False}, query)


def _with_need_teacher(result: dict, query: str) -> dict:
    """统一补齐 need_teacher：模型路由不返回它时按规则口径补。"""
    result = dict(result)
    if result.get("intent") == "teacher_workload":
        result["need_teacher"] = bool(
            result.get("need_teacher", _needs_teacher_workload(query))
        )
    else:
        result["need_teacher"] = bool(result.get("need_teacher", False))
    return result
