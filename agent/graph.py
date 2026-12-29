# -*- coding: utf-8 -*-
"""LangGraph 主流程：路由 → 工具/检索 → 生成 → 反思 → 返回。

图结构（可在设计说明书里画成架构图）：

    ┌────────┐  需要登录但未登录   ┌─────────┐
    │ route  │ ─────────────────▶ │ clarify │──▶ END
    └───┬────┘                    └─────────┘
        │ 制度类问题                    │ 工具类问题
        ▼                              ▼
    ┌─────────┐                   ┌────────┐
    │retrieve │──────────────────▶│  tool  │
    └────┬────┘                   └───┬────┘
         └──────────┬─────────────────┘
                    ▼
               ┌────────┐    ┌─────────┐
               │compose │───▶│ reflect │──▶ END
               └────────┘    └─────────┘

没有安装 LangGraph 时自动退化为同样的顺序执行，保证任何环境都能跑。
"""
from __future__ import annotations

import json
import time
import uuid

from agent.answer import (
    render_calc_clarify,
    render_diff,
    render_guidance,
    render_kb,
    render_process,
    render_progress,
    render_smalltalk,
    render_sutuo_calc,
    render_sutuo_diag,
    render_workload,
)
from agent.llm import chat, chat_json
from agent.pii import collect_terms, scrub_payload, scrub_text, student_brief
from agent.prompts import (
    ANSWER_PROMPT,
    FALLBACK_NO_HIT,
    FALLBACK_NO_STUDENT,
    FALLBACK_NO_TEACHER,
    INTENTS,
    REFLECT_PROMPT,
    VERIFY_REWRITE_PROMPT,
)
from policy.verify import verify_answer
from agent.router import classify
from agent.state import AgentState
from agent.tools_registry import catalog_for_prompt, execute, guess_sutuo_calc
from config import branding
from config.settings import LLM_REFLECT, llm_available
from data_access import repository as repo
from tools import knowledge_tool, sutuo_matcher, sutuo_tool

KB_INTENTS = {"sutuo_rules", "handbook_qa", "course_rules"}
TOOL_INTENTS = {
    "sutuo_calc", "sutuo_diff", "sutuo_diagnosis", "academic_progress", "process_guide",
    "teacher_workload", "policy_guidance",
}
# verify 硬校验强制的意图：新工具 + 有检索命中的制度问答（旧渲染器的派生数字不参与硬校验）
VERIFY_ENFORCED_INTENTS = {"teacher_workload", "policy_guidance"}

SUGGESTIONS = {
    "sutuo_diagnosis": ["给我一个素拓修读计划", "素拓学分怎么认定", "省级比赛二等奖能加多少素拓分"],
    "academic_progress": ["我有哪些课不及格", "素拓还差多少分", "选课规则是什么"],
    "sutuo_calc": ["我的素拓现在够了吗", "素拓办法对竞赛是怎么规定的", "哪类活动最容易拿分"],
    "sutuo_diff": ["学生干部任职不满一年还加不加分", "三大赛国家级一等奖现在多少分", "志愿服务时长还设不设上限"],
    "process_guide": ["奖助学金怎么申请", "学生证丢了怎么补办", "补考重修怎么报名"],
    "teacher_workload": ["教师指导工作量怎么算", "同一竞赛类型最多算几项", "国家级创新大赛金奖多少工作量分"],
    "policy_guidance": ["素拓活动怎么组织", "素拓学分申报材料怎么审核", "大创项目结题需要什么材料"],
    "sutuo_rules": ["我还差多少素拓分", "省级比赛能加几分", "新办法和旧办法有什么区别"],
    "course_rules": ["毕业要修多少学分", "挂科了怎么办", "培养方案怎么看"],
    "handbook_qa": ["素拓学分怎么算", "挂科会影响毕业吗", "怎么申请在读证明"],
    "smalltalk": ["我还差多少素拓分", "办理在读证明需要什么材料", "选课有哪些规则"],
}


def _trace(state: dict, node: str, detail: str) -> list[dict]:
    trace = list(state.get("trace") or [])
    trace.append({"node": node, "detail": detail, "ts": round(time.time(), 3)})
    return trace


def _student(state: dict) -> dict | None:
    sid = state.get("student_id") or ""
    return repo.get_student(sid) if sid else None


def _teacher(state: dict) -> dict | None:
    tid = str(state.get("teacher_id") or "").strip()
    if not tid:
        return None
    try:
        return repo.get_teacher(tid)
    except Exception:  # noqa: BLE001 - 教师档案缺失不影响主流程
        return None


def _sensitive_terms(state: dict) -> list[str]:
    """当前会话涉及的真实 PII 词（姓名/学号/工号），只用于拼 LLM 提示前脱敏。"""
    return collect_terms(
        _student(state), _teacher(state),
        extra=(state.get("student_id"), state.get("teacher_id")),
    )


def _json_block(data) -> str:
    try:
        text = json.dumps(data, ensure_ascii=False, default=str)
    except TypeError:
        text = str(data)
    return text[:5000]


# ---------------- 节点 ----------------

def node_route(state: dict) -> dict:
    query = state.get("query", "")
    student = _student(state)
    teacher = _teacher(state)
    if not teacher and state.get("teacher_id"):
        # 教师档案缺失时至少把工号带进去做脱敏，避免工号原样进提示词
        teacher = {"teacher_id": state.get("teacher_id")}
    result = classify(query, state.get("history"), student, teacher=teacher)
    intent = result["intent"]
    need_student = bool(INTENTS[intent]["need_student"])
    need_teacher = bool(result.get("need_teacher", INTENTS[intent].get("need_teacher", False)))

    return {
        "intent": intent,
        "intent_label": INTENTS[intent]["label"],
        "confidence": result["confidence"],
        "need_student": need_student,
        "need_teacher": need_teacher,
        "route_reason": result["reason"],
        "used_llm": bool(result.get("used_llm")),
        "trace": _trace(
            state,
            "意图路由",
            f"→ {INTENTS[intent]['label']}（{intent}），置信度 {result['confidence']:.2f}；{result['reason']}",
        ),
    }


def node_clarify(state: dict) -> dict:
    if state.get("need_teacher"):
        return {
            "answer": FALLBACK_NO_TEACHER,
            "citations": [],
            "suggested": ["教师指导工作量怎么算", "同一竞赛类型最多算几项"],
            "trace": _trace(state, "需要教师身份", "工作量汇总类问题需要教师身份，已提示登录"),
        }
    return {
        "answer": FALLBACK_NO_STUDENT,
        "citations": [],
        "suggested": ["素拓学分怎么认定", "办理在读证明需要什么材料"],
        "trace": _trace(state, "需要登录", "该问题涉及个人数据，已提示先登录"),
    }


def node_retrieve(state: dict) -> dict:
    intent = state.get("intent", "")
    # 算分/制度问答时排除"新旧对照"：它复述两版数字，先命中会把旧口径喂给模型
    exclude = None if intent == "sutuo_diff" else ("diff",)
    rag = knowledge_tool.search(state.get("query", ""), exclude_roles=exclude)
    detail = f"检索知识库：命中 {len(rag.get('hits', []))} 条" if rag.get("found") else "知识库未命中，将走降级话术"
    return {
        "rag": rag,
        "tool_name": "knowledge_search",
        "tool_args": {"query": state.get("query", "")},
        "tool_result": {"ok": rag.get("found", False), "tool": "knowledge_search",
                        "data": rag, "error": "" if rag.get("found") else rag.get("reason", "")},
        "trace": _trace(state, "知识检索", detail),
    }


_CALC_SYSTEM = """你是素拓学分参数抽取器。下面是我校《素质拓展学分实施办法》的全部条目与分值（唯一依据）：

{catalog}

抽取要求：
1. 从清单里选出**唯一**一个 item_id；清单里没有的条目不要编造。
2. 再按该条目"必填"的槽位抽参数：
   - matrix：level + award，用清单里出现的级别与奖项原名；
   - rank：rank（作者排名，第 1 作者填 1）；
   - cadre：grade（校级A~G / 院级A~E）+ appraisal（优秀/称职/不称职）；
   - per_hours：hours；per_time：times；option：option；
   - 有"团队系数"的条目额外给 role（负责人/核心成员/一般成员）。
3. 用户没说的槽位**直接省略**，不要默认、不要猜，系统会追问。
4. 只输出 JSON，不要解释：
{{"item_id": "...", "params": {{...}}, "why": "一句话理由"}}

示例：
用户：写一篇读书笔记能得多少分
输出：{{"item_id": "arts_reading", "params": {{"option": "评定合格", "times": 1}}, "why": "读书体会或读书笔记按篇计分"}}
用户：我是项目里的核心成员，创新大赛国家级一等奖
输出：{{"item_id": "academic_top_competition", "params": {{"level": "国家级", "award": "一等奖", "role": "核心成员"}}, "why": "三大赛团队按贡献度折算"}}
用户：核心刊物论文的第二作者
输出：{{"item_id": "academic_paper_core", "params": {{"rank": 2}}, "why": "核心刊物按作者排名 1/N 折算"}}
"""


def _merge_calc(rule: dict | None, llm: dict | None) -> dict | None:
    """合并"规则解析"与"模型抽取"。

    条目一律以规则解析结果为准（别名表是人工校对过的），模型只在
    规则没认出条目、或者规则缺槽位时补位；两边参数取并集后统一归一化。
    """
    if not rule and not llm:
        return None
    item_id = (rule or {}).get("item_id") or (llm or {}).get("item_id") or ""
    if item_id not in sutuo_tool.ITEMS:
        return None

    rule_params = dict((rule or {}).get("params") or {})
    llm_params = dict((llm or {}).get("params") or {}) if (llm or {}).get("item_id") == item_id else {}
    params = dict(rule_params)
    for key, value in llm_params.items():
        if value not in (None, "") and key not in params:
            params[key] = value
    params, notes = sutuo_matcher.normalize_params(item_id, params)

    return {
        "item_id": item_id,
        "params": params,
        "missing": sutuo_matcher.missing_slots(item_id, params),
        "candidates": (rule or {}).get("candidates") or [],
        "matched_by": (rule or {}).get("matched_by") or ("模型抽取" if llm else ""),
        "notes": notes,
        "why": (llm or {}).get("why", ""),
    }


def _history_user_text(history: list[dict], limit: int = 2) -> str:
    """只取上一轮的**用户原话**拼进检索词。

    不能把助手的长答案拼进去：里面全是分值，会把槽位抽歪。
    """
    texts = [str(m.get("content", "")) for m in (history or []) if m.get("role") == "user"]
    return " ".join(texts[-limit:])


def _borrow_slots(rule: dict, query: str, history: list[dict]) -> dict:
    """把上一轮问题里已经说过的槽位补进本轮结果（多轮补参数）。"""
    item_id = rule.get("item_id", "")
    if not item_id:
        return rule
    context = (query + " " + _history_user_text(history)).strip()
    extra = sutuo_matcher.extract_params(context, item_id)
    params = dict(rule.get("params") or {})
    for key, value in extra.items():
        if key not in params and value not in (None, ""):
            params[key] = value
    params, _notes = sutuo_matcher.normalize_params(item_id, params)
    rule["params"] = params
    rule["missing"] = sutuo_matcher.missing_slots(item_id, params)
    return rule


def _calc_args(state: dict) -> dict | None:
    """算分参数：规则解析优先，模型只在规则不确定时兜底。

    规则优先不只是为了省钱：别名表与槽位是确定性的，模型每次重判一遍
    既慢又不可复现，还会把"读书笔记"这类条目就近归错。

    多轮：上一轮说了"挑战杯省级二等奖"，这一轮只回"我是核心成员"，
    也要能接着算——只在"本轮没认出条目"或"认出但缺槽位"时才借用历史，
    避免换个话题还把上一个活动的参数带进来。
    """
    query = state.get("query", "")
    history = state.get("history") or []
    rule = sutuo_matcher.guess_calc(query)

    if not rule and sutuo_matcher.has_slot_words(query):
        borrowed = sutuo_matcher.guess_calc(
            (query + " " + _history_user_text(history)).strip()
        )
        if borrowed and not borrowed.get("missing"):
            state["calc_source"] = "规则解析（结合上一轮）"
            return borrowed
        rule = borrowed or rule

    if rule and rule.get("missing"):
        rule = _borrow_slots(rule, query, history)
        if not rule.get("missing"):
            state["calc_source"] = "规则解析（结合上一轮）"
            return rule

    if rule and not rule.get("missing"):
        state["calc_source"] = "规则解析"
        return rule

    llm = None
    data = chat_json([
        {"role": "system", "content": _CALC_SYSTEM.format(catalog=catalog_for_prompt())},
        # PII 最小化：只送脱敏后的问句（学号/工号替换成匿名 id）
        {"role": "user", "content": scrub_text(query, terms=_sensitive_terms(state))},
    ])
    if data and str(data.get("item_id") or "") in sutuo_tool.ITEMS:
        params, notes = sutuo_matcher.normalize_params(str(data["item_id"]), data.get("params") or {})
        llm = {
            "item_id": str(data["item_id"]),
            "params": params,
            "notes": notes,
            "why": str(data.get("why") or "")[:120],
        }
        state["calc_source"] = "规则 + 模型抽取" if rule else "模型抽取"

    merged = _merge_calc(rule, llm)
    if merged and not merged["missing"]:
        state["calc_source"] = state.get("calc_source") or "规则解析"
    return merged


def node_tool(state: dict) -> dict:
    intent = state.get("intent", "")
    query = state.get("query", "")
    sid = state.get("student_id", "")

    if intent == "sutuo_calc":
        args = _calc_args(state)
        if not args:
            match = sutuo_matcher.resolve_item(query)
            candidates = match.get("candidates") or []
            tip = sutuo_matcher.candidates_text(candidates)
            error = ("没能确定是哪一项素拓活动" + ("，你是想说：" + tip + "？" if tip else ""))
            return {
                "tool_name": "sutuo_calc",
                "tool_args": {},
                "tool_result": {"ok": False, "tool": "sutuo_calc", "error": error,
                                "candidates": candidates},
                "calc_meta": {"candidates": candidates, "matched_by": match.get("matched_by", "")},
                "needs_clarify": True,
                "trace": _trace(state, "工具调用", "未识别出活动类型，给出候选并追问"),
            }

        meta = {
            "item_id": args.get("item_id", ""),
            "params": args.get("params") or {},
            "matched_by": args.get("matched_by", ""),
            "candidates": args.get("candidates") or [],
            "source": state.get("calc_source", ""),
            "notes": args.get("notes") or [],
        }

        if args.get("missing"):
            missing = args["missing"]
            error = sutuo_matcher.slot_question(args["item_id"], missing, query)
            return {
                "tool_name": "sutuo_calc",
                "tool_args": args,
                "tool_result": {
                    "ok": False, "tool": "sutuo_calc", "error": error,
                    "item_id": args["item_id"], "missing": missing,
                },
                "calc_meta": {**meta, "missing": missing},
                "needs_clarify": True,
                "trace": _trace(
                    state, "工具调用",
                    "已识别条目「" + sutuo_matcher.item_name(args["item_id"]) + "」，还缺参数："
                    + "、".join(missing) + "，准备追问",
                ),
            }

        result = execute("sutuo_calc", args, sid)
        if result.get("ok"):
            credits = (result.get("data") or {}).get("credits")
            detail = (
                "调用 sutuo_calc(" + args["item_id"] + ") → "
                + sutuo_matcher.item_name(args["item_id"]) + " " + str(credits) + " 学分"
            )
        else:
            detail = "工具报错：" + str(result.get("error"))
        return {"tool_name": "sutuo_calc", "tool_args": args, "tool_result": result,
                "calc_meta": meta, "trace": _trace(state, "工具调用", detail)}

    if intent == "sutuo_diff":
        result = execute("policy_diff", {"query": query}, sid)
        data = (result.get("data") or {}) if result.get("ok") else {}
        mode = data.get("mode")
        if mode == "change":
            topic = (data.get("changes") or [{}])[0].get("topic", "")
            detail = f"对照条目：{topic}（含新旧条款与影响）"
        elif mode == "score":
            detail = f"命中 {len(data.get('scores') or [])} 组新旧算例，输出分值对照表"
        else:
            detail = "未命中具体条目，输出新旧办法总览"
        return {"tool_name": "policy_diff", "tool_args": {"query": query},
                "tool_result": result, "trace": _trace(state, "工具调用", detail)}

    if intent == "teacher_workload":
        args = {"query": query, "history": state.get("history") or []}
        # scope/college 一并下传：工具层据此判定"能否查该教师工作量"。
        # 不传的话工具层只能看到 role，而 admin 与 scope=全校的教师都要算全校范围，
        # 判定必然写错（这正是本轮 P0 越权的成因之一）。
        result = execute(
            "teacher_workload", args, sid,
            teacher_id=state.get("teacher_id", ""), role=state.get("role", "student"),
            scope=state.get("scope", "") or "", college=state.get("college", "") or "",
        )
        data = result.get("data") or {}
        mode = data.get("mode")
        if result.get("ok") and mode == "summary":
            workload = data.get("workload") or {}
            detail = (
                "查询教师工作量汇总：" + str(workload.get("teacher_id", "")) + " "
                + str(workload.get("year", "")) + " 年，合计 " + str(workload.get("total")) + " 分"
            )
        elif result.get("ok") and mode == "calc":
            base = data.get("base") or {}
            detail = (
                "计算工作量分值：" + str(base.get("table_id") or "") + " → "
                + str(base.get("base_points")) + " 分"
            )
        elif result.get("ok"):
            detail = "返回工作量计算口径：" + "、".join(str(topic) for topic in (data.get("topics") or []))
        else:
            detail = "工具报错：" + str(result.get("error"))
        return {"tool_name": "teacher_workload", "tool_args": args, "tool_result": result,
                "calc_meta": {"mode": mode, "parse_reason": data.get("parse_reason", "")},
                "trace": _trace(state, "工具调用", detail)}

    if intent == "policy_guidance":
        args = {
            "query": query,
            "context": {"role": state.get("role", "student"), "teacher_id": state.get("teacher_id", "")},
        }
        result = execute(
            "policy_guidance", args, sid,
            teacher_id=state.get("teacher_id", ""), role=state.get("role", "student"),
        )
        data = result.get("data") or {}
        steps = data.get("steps") or []
        if result.get("ok"):
            detail = "生成工作指引：" + str(data.get("title") or "") + "（" + str(len(steps)) + " 步）"
        else:
            detail = "工具报错：" + str(result.get("error"))
        return {"tool_name": "policy_guidance", "tool_args": args, "tool_result": result,
                "trace": _trace(state, "工具调用", detail)}

    if intent == "sutuo_diagnosis":
        result = execute("sutuo_diagnose", {}, sid)
        detail = "读取素拓记录，计算三模块学分缺口" if result["ok"] else result["error"]
    elif intent == "academic_progress":
        result = execute("academic_progress", {}, sid)
        detail = "汇总成绩、培养方案、素拓记录，生成毕业资格清单" if result["ok"] else result["error"]
    elif intent == "process_guide":
        result = execute("process_guide", {"query": query}, sid)
        hit = (result.get("data") or {}).get("process")
        detail = f"匹配到流程：{hit['name']}" if result["ok"] and hit else "未匹配到流程，走知识库兜底"
    else:
        result = {"ok": False, "tool": intent, "error": "没有对应工具"}
        detail = "未找到对应工具"

    return {"tool_name": result.get("tool", intent), "tool_args": {"query": query},
            "tool_result": result, "trace": _trace(state, "工具调用", detail)}


def _calc_citations(data: dict) -> list[dict]:
    """算分也必须带规则 citation（契约 §4.2）：出处来自规则库的条款号。"""
    if not isinstance(data, dict) or not data.get("clause"):
        return []
    return [{
        "source": "01_素质拓展学分实施办法.md",
        "heading": data.get("module_name") or data.get("name") or "计分标准",
        "clause": str(data.get("clause") or ""),
        "score": 1.0,
        "snippet": str(data.get("detail") or "")[:200],
    }]


def _template_answer(state: dict) -> tuple[str, list[dict]]:
    intent = state.get("intent", "")
    result = state.get("tool_result") or {}
    data = result.get("data") if isinstance(result.get("data"), dict) else {}

    if intent == "smalltalk":
        return render_smalltalk(), []
    if intent in KB_INTENTS:
        return render_kb(state.get("rag") or {}), (state.get("rag") or {}).get("citations", [])

    if intent == "teacher_workload":
        payload = result.get("data") or {}
        # 越权拒绝必须走独立话术：拒绝返回的 data 里带着 mode=summary，
        # 若照旧进 render_workload 会渲染出一张**全是破折号的汇总表**
        # （"合计工作量：— 分（计入 — 项）"），既像故障又可能被误读成"查到但为 0"。
        if payload.get("denied"):
            return str(result.get("error") or "无权查询该教师的工作量"), []
        if result.get("ok") and payload:
            return render_workload(payload), payload.get("citations") or []
        # 非越权的工具失败（例如缺教师身份）：保留原有"失败 + 原因"口径
        return "查询教师指导工作量失败：" + str(result.get("error", "未知错误")), []

    if intent == "policy_guidance":
        payload = result.get("data") or {}
        if result.get("ok"):
            return render_guidance(payload), payload.get("citations") or []
        return "生成工作指引失败：" + str(result.get("error", "未知错误")), []

    if intent == "sutuo_calc":
        if result.get("ok") and data:
            return render_sutuo_calc(data), _calc_citations(data)
        return render_calc_clarify(result, state.get("calc_meta")), []

    if intent == "sutuo_diff":
        if result.get("ok") and data:
            return render_diff(data), []
        return f"读取新旧制度对照表失败：{result.get('error', '未知错误')}", []

    if intent == "sutuo_diagnosis":
        if result.get("ok"):
            return render_sutuo_diag(data.get("diagnosis", {}), data.get("plan")), []
        return f"读取素拓记录失败：{result.get('error', '未知错误')}", []

    if intent == "academic_progress":
        if result.get("ok"):
            return render_progress(data), []
        return f"读取学业数据失败：{result.get('error', '未知错误')}", []

    if intent == "process_guide":
        if result.get("ok") and data.get("found"):
            return render_process(data), []
        # 没匹配到流程时，用知识库做一次兜底检索
        rag = state.get("rag") or knowledge_tool.search(state.get("query", ""))
        if rag.get("found"):
            return render_kb(rag), rag.get("citations", [])
        from agent.prompts import FALLBACK_NO_HIT

        return FALLBACK_NO_HIT, []

    return "我暂时没能理解这个问题，可以换个说法再问一次。", []


def _facts_block(state: dict) -> str:
    """拼给 LLM 的事实块：工具结果/引用/校验问题都先做 PII 脱敏（task-23）。"""
    terms = _sensitive_terms(state)
    parts = []
    if state.get("tool_result"):
        parts.append("工具结果：\n" + scrub_text(
            _json_block(scrub_payload(state["tool_result"])), terms=terms
        ))
    rag = state.get("rag") or {}
    if rag.get("context"):
        parts.append("参考资料：\n" + scrub_text(str(rag["context"])[:4000], terms=terms))
    citations = state.get("citations") or []
    if citations:
        parts.append("引用条款：\n" + scrub_text(
            _json_block(scrub_payload(citations))[:3000], terms=terms
        ))
    verify = state.get("verify") or {}
    if verify.get("problems"):
        problems = "；".join(str(item) for item in verify["problems"][:3])
        parts.append("上轮校验问题：\n" + scrub_text(problems, terms=terms))
    return "\n\n".join(parts) or "（无）"


def _llm_answer(state: dict) -> tuple[str | None, list[dict]]:
    """LLM 回答：提示词做 PII 最小化（task-23）。

    送模型的是：专业/年级/匿名 id、脱敏后的工具结果与历史，不含姓名/学号/工号；
    用户可见模板回答仍来自真实数据（见 _template_answer），二者互不影响。
    """
    if not llm_available():
        return None, []
    rag = state.get("rag") or {}
    terms = _sensitive_terms(state)
    student_desc = student_brief(_student(state))
    history = state.get("history") or []
    history_text = "\n".join(
        f"{'学生' if m.get('role') == 'user' else '助手'}：{str(m.get('content', ''))[:150]}"
        for m in history[-6:]
    ) or "（无）"
    history_text = scrub_text(history_text, terms=terms)
    safe_query = scrub_text(state.get("query", ""), terms=terms)
    tool_block = scrub_text(_json_block(scrub_payload(state.get("tool_result") or {})), terms=terms)
    rag_block = scrub_text(str(rag.get("context") or "（无）")[:4500], terms=terms)

    answer = chat([
        {
            "role": "system",
            "content": ANSWER_PROMPT.format(
                brand=branding.display_name(),
                tool_block=tool_block,
                rag_block=rag_block,
                student_desc=student_desc,
                history=history_text,
                query=safe_query,
            ),
        },
        {"role": "user", "content": safe_query},
    ])
    return answer, (rag.get("citations") or [])


def node_compose(state: dict) -> dict:
    intent = state.get("intent", "")
    template, citations = _template_answer(state)
    # 需要用户确认条目/补参数时，模板话术比模型自由发挥更准，也更省钱
    answer, llm_citations = (None, []) if state.get("needs_clarify") else _llm_answer(state)

    if answer:
        final = answer
        used_llm = True
        detail = "大模型基于工具结果生成回答"
        if llm_citations:
            citations = llm_citations
    else:
        final = template
        used_llm = False
        detail = "离线模板渲染（数字与引用均来自工具/检索）"

    return {
        "answer": final,
        "citations": citations,
        "used_llm": used_llm,
        "suggested": SUGGESTIONS.get(intent, []),
        "trace": _trace(state, "生成回答", detail),
    }


def _verify_current(state: dict, answer: str, citations: list[dict]) -> dict:
    hits = (state.get("rag") or {}).get("hits") or []
    return verify_answer(
        answer, state.get("tool_result") or {}, citations or [], hits, state.get("intent", "")
    )


def node_reflect(state: dict) -> dict:
    """反思校验：规则检查 + policy.verify 逐句校验 + （在线时）模型自检。

    分工：
    - 规则硬问题（空回答 / 工具失败 / 缺引用）→ 影响用户可见文本；
    - verify 硬规则（数字可回查 / 引用不越界 / 结论与工具一致）只对
      "新工具 + 有检索命中的制度问答"强制执行：旧的学分渲染器里有
      "团队折算提示"这类派生数字，历史测试依赖其原文，强行改写会把正确口径改坏；
      所以 verify 结果始终记录进返回，但只在强制意图上触发"重写一次/回退模板"；
    - 模型自检提示只进 notes / trace，不污染答案。
    """
    answer = state.get("answer") or ""
    intent = state.get("intent", "")
    citations = list(state.get("citations") or [])
    problems: list[str] = []   # 规则硬问题：会影响用户可见文本
    notes: list[str] = []      # 模型自检提示：只进 trace / 徽标
    # PII 最小化（task-23）：所有送 LLM 的文本先脱敏；返回给用户的 answer 保持原文
    terms = _sensitive_terms(state)

    if not answer.strip():
        problems.append("回答为空")

    result = state.get("tool_result") or {}
    # 越权拒绝是**预期结果**，不是"工具故障"：答案正文已经给了明确原因与替代路径，
    # 再追加一条"⚠️ 工具未成功执行：只能查询本人工作量…"只是把同一句话印两遍，
    # 还会让用户以为是系统出错（甚至以为再试一次就能查到）。
    denied = bool((result.get("data") or {}).get("denied")) if isinstance(
        result.get("data"), dict
    ) else False
    if intent in TOOL_INTENTS and intent != "sutuo_calc" and not result.get("ok") and not denied:
        problems.append(f"工具未成功执行：{result.get('error', '')}")

    if intent in KB_INTENTS:
        rag = state.get("rag") or {}
        if rag.get("found") and not citations:
            problems.append("制度类回答缺少引用来源")
        if not rag.get("found") and "未找到" not in answer and "不足" not in answer:
            problems.append("检索未命中但没有降级说明")

    # ---- policy.verify 逐句校验（契约 §3.3 / §4.2） ----
    verify = _verify_current(state, answer, citations)
    rag = state.get("rag") or {}
    hits = rag.get("hits") or []
    enforce_verify = intent in VERIFY_ENFORCED_INTENTS or (intent in KB_INTENTS and bool(hits))
    if enforce_verify and answer.strip() and not verify["pass"]:
        if llm_available() and LLM_REFLECT and state.get("used_llm"):
            rewritten = chat([
                {"role": "system", "content": VERIFY_REWRITE_PROMPT.format(
                    answer=scrub_text(answer, terms=terms),
                    problems=scrub_text(
                        "；".join(str(item) for item in verify["problems"][:3]) or "（未列出）",
                        terms=terms,
                    ),
                    facts=_facts_block(state),
                )},
                {"role": "user", "content": "请严格重写这条回答。"},
            ])
            if rewritten:
                candidate = _verify_current(state, rewritten, citations)
                if candidate["pass"]:
                    answer = rewritten
                    verify = candidate
                    notes.append("verify 未通过，已严格重写一次并通过")
        if not verify["pass"]:
            template, template_citations = _template_answer(state)
            if template:
                answer = template
                if template_citations:
                    citations = template_citations
                verify = _verify_current(state, answer, citations)
            if not verify["pass"]:
                answer += "\n\n> ⚠️ 待核实：" + "；".join(verify["problems"][:2])
                problems.extend(verify["problems"])
            else:
                notes.append("verify 未通过，已回退模板回答")
        verify["enforced"] = True
    elif answer.strip() and not verify["pass"]:
        # 非强制意图（旧学分渲染器的"团队折算提示"等派生数字不在工具结果里）：
        # verify 仍执行并记录，但降级为 advisory，不污染答案、不让前端误报。
        verify = {
            **verify,
            "enforced": False,
            "advisory_problems": list(verify.get("problems") or []),
            "pass": True,
            "problems": [],
        }

    # 在线时让模型再检查一遍是否有幻觉数字
    if llm_available() and LLM_REFLECT and state.get("used_llm") and not problems:
        data = chat_json([
            {"role": "system", "content": REFLECT_PROMPT.format(
                query=scrub_text(state.get("query", ""), terms=terms),
                answer=scrub_text(answer, terms=terms),
                facts=_facts_block(state),
            )},
            {"role": "user", "content": "请检查并输出 JSON。"},
        ])
        if data and data.get("pass") is False:
            notes = [str(p)[:120] for p in (data.get("problems") or [])[:3]]
            # 只有"数字是编的"这种硬错误才重写一次；措辞/详略问题不重写
            if any(("幻觉" in n or "编造" in n) for n in notes):
                fix_hint = str(data.get("fix_hint") or "")
                if fix_hint:
                    revised = chat([
                        {"role": "system", "content": "请根据修改建议重写回答，保持简洁、中文、不改动工具给出的数字。"},
                        {"role": "user", "content": (
                            "原回答：\n" + scrub_text(answer, terms=terms)
                            + "\n\n修改建议：" + scrub_text(fix_hint, terms=terms)
                        )},
                    ])
                    if revised:
                        answer = revised

    if problems:
        answer += "\n\n> ⚠️ 自查提示：" + "；".join(problems) + "。建议向辅导员或相关部门再确认。"

    passed = not problems
    if problems:
        detail = "发现问题：" + "；".join(problems)
    elif notes:
        detail = f"通过（模型提示 {len(notes)} 条风险，仅记录不修改答案）"
    elif verify.get("problems"):
        detail = "通过（verify 提示 " + str(len(verify["problems"])) + " 条，仅记录不修改答案）"
    else:
        detail = "通过"
    return {
        "answer": answer,
        "citations": citations,
        "verify": verify,
        "reflect": {"pass": passed, "problems": problems, "notes": notes},
        "trace": _trace(state, "反思校验", detail),
    }


def _next_after_route(state: dict) -> str:
    intent = state.get("intent", "")
    if state.get("need_teacher") and not state.get("teacher_id"):
        return "clarify"
    if state.get("need_student") and not state.get("student_id"):
        return "clarify"
    if intent == "smalltalk":
        return "compose"
    if intent in KB_INTENTS:
        return "retrieve"
    return "tool"


# ---------------- 组装 ----------------

def build_graph():
    """编译 LangGraph；失败返回 None，由 fallback 顺序执行。"""
    try:
        from langgraph.graph import END, START, StateGraph

        graph = StateGraph(AgentState)
        graph.add_node("route", node_route)
        graph.add_node("clarify", node_clarify)
        graph.add_node("retrieve", node_retrieve)
        graph.add_node("tool", node_tool)
        graph.add_node("compose", node_compose)
        graph.add_node("reflect", node_reflect)
        graph.add_edge(START, "route")
        graph.add_conditional_edges(
            "route", _next_after_route,
            {"clarify": "clarify", "retrieve": "retrieve", "tool": "tool", "compose": "compose"},
        )
        graph.add_edge("clarify", END)
        graph.add_edge("retrieve", "compose")
        graph.add_edge("tool", "compose")
        graph.add_edge("compose", "reflect")
        graph.add_edge("reflect", END)
        return graph.compile()
    except Exception:  # noqa: BLE001 - 环境未装 LangGraph 时退化
        return None


GRAPH = build_graph()


def _run_fallback(state: dict) -> dict:
    """与图等价的顺序执行，保证没有 LangGraph 也能演示。"""
    state.update(node_route(state))
    nxt = _next_after_route(state)
    if nxt == "clarify":
        state.update(node_clarify(state))
        return state
    if nxt == "retrieve":
        state.update(node_retrieve(state))
    else:
        state.update(node_tool(state))
    state.update(node_compose(state))
    state.update(node_reflect(state))
    return state


def run(state: dict) -> dict:
    """执行一次完整的智能体流程。"""
    state = dict(state or {})
    state.setdefault("trace", [])
    state.setdefault("history", [])
    state.setdefault("meta", {})
    state.setdefault("needs_clarify", False)
    state.setdefault("calc_meta", {})
    # B2：身份 / 请求 id / 校验结果默认值（service 会传真实值）
    state.setdefault("teacher_id", "")
    state.setdefault("student_id", state.get("student_id") or "")
    state.setdefault("role", "student")
    # 数据范围默认空 = 非全校（fail-closed：漏传不会变成"可以查任何人"）
    state.setdefault("scope", "")
    state.setdefault("college", "")
    state.setdefault("run_id", uuid.uuid4().hex[:16])
    state.setdefault("need_teacher", False)
    state.setdefault("verify", {})
    if GRAPH is not None:
        try:
            return dict(GRAPH.invoke(state))
        except Exception as exc:  # noqa: BLE001 - 图执行异常时兜底
            state["trace"] = _trace(state, "图执行异常", str(exc))
    return _run_fallback(state)
