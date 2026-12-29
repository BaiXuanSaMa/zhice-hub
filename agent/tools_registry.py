# -*- coding: utf-8 -*-
"""工具注册表：工具定义（给大模型看）+ 真实执行（给系统跑）。

原则：大模型只负责"选工具、填参数"，结果一定由本地代码计算，
这样答辩时才能理直气壮地说"工具是真执行的"。
"""
from __future__ import annotations

import re
from pathlib import Path

from data_access import repository as repo
from tools import (
    academic_tool,
    diff_tool,
    knowledge_tool,
    process_tool,
    sutuo_matcher,
    sutuo_tool,
    workload_tool,
)

# 工具契约说明：**本文件不再维护一份 OpenAI tools 定义**。
#
# 历史包袱（本轮清理的 dead code）：这里曾有一份 TOOL_SPECS 列表，与
# agent/prompts.py 的 INTENTS、agent/graph.py 的路由**三套并行**，全仓没有任何调用方
# （只有 scripts/make_intro_pptx.py 的注释提到它的名字）。三套并行必然漂移，
# 结果是"模型以为有这个工具、路由却不派发"，或反过来。
# 现在工具契约只有一份真相：
#   - 意图与工具名：agent/prompts.py INTENTS
#   - 实际执行与参数说明：本文件的 execute() / _execute_teacher_workload()
# 新增工具时请改上面两处，不要再恢复第二份 schema 列表。


# ---------------- 条目解析：统一走 tools/sutuo_matcher ----------------

def guess_sutuo_calc(query: str) -> dict | None:
    """离线兜底：把自然语言映射成 (item_id, params)。

    真正的解析在 tools/sutuo_matcher.py（全量别名 + 槽位抽取 + 候选澄清），
    这里只保留历史函数名，避免上层与测试跟着改。返回 None 表示"没认出来"，
    由上层给出确认式追问，而不是硬猜一个条目。
    """
    guess = sutuo_matcher.guess_calc(query)
    if not guess:
        return None
    return {"item_id": guess["item_id"], "params": guess["params"]}


# ---------------- 执行 ----------------

# 新旧对照的话术里要带上"这是哪一版"，所以标题写成年份而不是"旧/新"
DIFF_YEARS = {"old": "示例口径一", "new": "示例口径二"}

# 泛问"改了什么"时不该只挑一条答，直接给总览
_DIFF_GENERIC = [
    "有什么不同", "有什么区别", "哪些变化", "什么变化", "有什么变化", "改了哪些",
    "改了什么", "改了哪些", "修订了", "总览", "整体", "都变",
]
_DIFF_ITEMS = [
    "干部", "竞赛", "论文", "著作", "志愿", "献血", "读书", "证书", "专利",
    "软著", "团队", "级别", "排名", "名次", "时限", "归档", "流程", "模块", "学分",
]


def _is_generic_diff(keyword: str) -> bool:
    return any(g in keyword for g in _DIFF_GENERIC) and not any(i in keyword for i in _DIFF_ITEMS)


def policy_diff(query: str) -> dict:
    """把一句自然语言问句映射成新旧对照结果。

    命中变化条目就给条目；只命中算例就给分值表；泛问就给总览，
    避免用户问了冷门项却收到一个空回答。
    """
    keyword = (query or "").strip()
    if not keyword or _is_generic_diff(keyword):
        return {"mode": "summary", "keyword": keyword, "summary": diff_tool.summary()}

    changes = diff_tool.changes(keyword)[:2]
    scores = diff_tool.scores(keyword)[:3]
    if changes:
        return {"mode": "change", "keyword": keyword, "changes": changes, "scores": scores}
    if scores:
        return {"mode": "score", "keyword": keyword, "changes": [], "scores": scores}
    return {"mode": "summary", "keyword": keyword, "changes": [], "scores": [], "summary": diff_tool.summary()}


# ---------------- 教师工作量（B2） ----------------

WORKLOAD_SOURCE_FALLBACK = "10_素拓指导教师工作量计算办法.md"


def _workload_meta() -> dict:
    try:
        return dict(workload_tool.rules().get("meta") or {})
    except Exception:  # noqa: BLE001 - 规则没加载时也要能给出可读错误
        return {}


def _workload_source() -> str:
    meta = _workload_meta()
    doc_file = str(meta.get("doc_file") or "").strip()
    if doc_file:
        return Path(doc_file).name
    return WORKLOAD_SOURCE_FALLBACK


def _workload_citation(clause: str = "", snippet: str = "", heading: str = "") -> dict:
    """工作量规则 citation（契约 §4.2：工作量必须把规则条款放进 citations）。"""
    return {
        "source": _workload_source(),
        "heading": heading or "指导教师工作量计算办法",
        "clause": str(clause or ""),
        "score": 1.0,
        "snippet": str(snippet or "")[:220],
    }


def _pct(value: object, fallback: str = "") -> str:
    """比例 -> 百分数文本；取不到值返回空串（调用方据此**省略该条**，不写死兜底数字）。"""
    try:
        return f"{float(value):.0%}"
    except (TypeError, ValueError):
        return fallback


def _workload_limit_notes(limits: dict) -> list[str]:
    """把规则 limits 转成可直接展示的中文（数字都进了 tool_result，便于 verify 回查）。

    数字**全部从规则读值**，不再写 "40%"/4/60/5% 这类兜底常量：
    旧实现用 `limits.get(k) or 4` 之类兜底，规则文件一旦改数值（比如 4 项上限调成 3），
    只要调用方传进来的 limits 缺失该键，答案就会回退到硬编码的旧数字，
    而答案里的"4 项"与实际校验用的 3 项不一致，老师按答案报材料会被退回。
    现在缺失的项**整条省略**——宁可少说一句，也不要说出与实际校验不一致的数字。
    """
    limits = limits or {}
    notes: list[str] = []

    share = _pct(limits.get("first_advisor_min_share"))
    if share:
        notes.append(f"第一指导教师占比不得低于 {share}")
    cap = limits.get("first_advisor_max_projects_per_type")
    if cap is not None:
        notes.append(
            f"同一年同一竞赛类型第一指导教师最多 {cap:g} 项"
            "（仅竞赛类；社会实践、学生组织、大创不参与）"
        )
    notes.append("同一作品同一年同类竞赛获多级奖励只计最高级别。")
    notes.extend(str(limits[key]) for key in ("point_value_note", "high_quality_cap_note") if limits.get(key))
    return notes


def _workload_rule_items(topics: list[str]) -> list[dict]:
    rules = workload_tool.rules()
    cfg = rules.get("rules") or {}
    special = rules.get("special_rules") or {}
    items: list[dict] = []

    def add(topic: str, title: str, text: str, clause: str) -> None:
        items.append({"topic": topic, "title": title, "text": text, "clause": clause})

    for topic in topics:
        if topic == "share":
            add(
                topic,
                "分配比例要求",
                "同一项目多位指导教师按指导顺序分配：" + str(cfg.get("share_order") or "")
                + "；分配比例合计必须为 1（" + str(cfg.get("share_sum_tolerance") or "") + " 容差）；"
                + _pct(cfg.get("first_advisor_min_share"), "40%") + "（第八条）。",
                "第八条",
            )
        elif topic == "cap":
            add(
                topic,
                "4 项上限",
                str(cfg.get("first_advisor_cap_scope") or "")
                + "；保留口径：" + str(cfg.get("first_advisor_cap_keep") or "")
                + "（第八条：同一年同一类型的比赛第一指导老师指导项目分值计算不超过 4 项）。",
                "第八条",
            )
        elif topic == "dedupe":
            add(
                topic,
                "同一作品去重",
                str(cfg.get("same_work_dedupe_scope") or "")
                + "；" + str(cfg.get("no_double_count") or "")
                + "（第八条）。",
                "第八条",
            )
        elif topic == "money":
            add(
                topic,
                "演示分值与金额",
                str(cfg.get("point_value_note") or "") + " " + str(cfg.get("high_quality_cap_note") or ""),
                "示例工作量规则",
            )
        elif topic == "special":
            team = special.get("social_practice_team") or {}
            org = special.get("student_org") or {}
            points = team.get("points") or {}
            add(
                topic,
                "社会实践重点团队与校级学生组织",
                "社会实践重点团队指导教师：" + "、".join(f"{key} {value} 分" for key, value in points.items())
                + "（同一团队同一年度只取最高等级）；"
                + f"校级学生组织指导教师 {org.get('points_per_year')} 分/年（服务年数可累计）。",
                str(team.get("clause") or "第十二条（四）"),
            )
        elif topic == "overview":
            categories = rules.get("categories") or {}
            names = "、".join(
                str(cfg_item.get("name") or key) + "（" + str(cfg_item.get("clause") or "") + "）"
                for key, cfg_item in categories.items()
            )
            table_count = len(rules.get("tables") or {})
            add(
                topic,
                "工作量计算办法总览",
                f"《{rules.get('meta', {}).get('title') or '指导教师工作量计算办法'}》共 {table_count} 张分值表，"
                f"分三类：{names}。计算规则另有分配比例、4 项上限、同作品去重与金额提示。",
                "第十条至第十三条",
            )
    return items


# 越权拒绝文案（对话路径）。前端/测试按这句话提示用户改用教师工作台。
WORKLOAD_SCOPE_DENIED = "只能查询本人工作量（如需查询其他教师请使用教师工作台）"


def _audit_workload_deny(*, actor: str, requested: str, own: str, role: str,
                         scope: str, reason: str, query: str) -> None:
    """对话路径的越权尝试必须留审计（REST 路径一直有，对话路径原来一条都没有）。"""
    try:
        repo.write_audit(
            actor_id=actor or None,
            action="teacher.workload.deny",
            target=f"chat_workload:{(requested or own or '').strip()}",
            detail={
                "requested": requested,
                "own": own,
                "role": role,
                "scope": scope,
                "reason": reason,
                "channel": "agent_tool",
                "query": query[:200],
            },
        )
    except Exception:  # noqa: BLE001 - 审计失败不能改变拒绝语义
        pass


def _execute_teacher_workload(args: dict, teacher_id: str, *, role: str = "",
                              scope: str = "", college: str = "") -> dict:
    """教师工作量工具（对话路径）。

    ⚠️ P0 越权修复要点（评审已实测复现）：
    原实现 resolved = args.get("teacher_id") or teacher_id，即**优先采信入参**，
    而入参里的 teacher_id 来自问题文本/模型抽取（"T9900001 2024 年工作量汇总"）。
    结果任何登录用户（含学生、匿名访客）在聊天框里敲一个工号，就能拿到该教师
    全年工作量与项目明细，且不写任何 audit_log。

    现在的口径（fail-closed）：
    1. 登录态工号 teacher_id 是唯一可信来源，入参只用来"请求"，不能用来"授权"；
    2. 解析出的目标工号必须过 api.scope.check_workload_teacher 判定；
    3. 判定拒绝 -> ok=False + 固定文案 + 写审计，绝不回落到"就查他吧"；
    4. 无论判定结果如何，真正查询的工号只能是判定通过后的 teacher_id。
    """
    from agent import workload_nlu
    from api import scope as api_scope

    query = str(args.get("query") or "")
    history = args.get("history")
    if not isinstance(history, list):
        history = []

    own_teacher_id = (teacher_id or "").strip()
    # 入参里的工号只当作"用户想查谁"的意向，不参与授权
    requested_hint = str(args.get("teacher_id") or "").strip()

    # 解析时把"意向工号"喂进去，这样才能知道用户到底在问谁；
    # 但它不会让人拿到别人的数据（下面统一过范围判定）。
    parsed = workload_nlu.parse(query, teacher_id=requested_hint or own_teacher_id,
                                history=history)
    mode = parsed.get("mode")

    if mode == "summary":
        requested_teacher = str(parsed.get("teacher_id") or requested_hint or own_teacher_id or "").strip()
        decision = api_scope.check_workload_teacher(
            role=role,
            scope=scope,
            own_teacher_id=own_teacher_id,
            requested_teacher_id=requested_teacher,
        )
        if not decision.allowed:
            _audit_workload_deny(
                actor=own_teacher_id, requested=requested_teacher, own=own_teacher_id,
                role=role, scope=scope, reason=decision.code, query=query,
            )
            error = WORKLOAD_SCOPE_DENIED if decision.code in (
                api_scope.DENY_CROSS_TEACHER, api_scope.DENY_NO_OWN_TEACHER_ID,
            ) else decision.message
            return {
                "ok": False,
                "tool": "teacher_workload",
                "error": error,
                "data": {
                    "mode": "summary",
                    "query": query,
                    "denied": True,
                    "deny_code": decision.code,
                    "requested_teacher_id": requested_teacher,
                    "own_teacher_id": own_teacher_id,
                    "role": role,
                    "scope": scope,
                },
            }
        # 判定通过后，唯一可用的工号来自判定结果（= 自己的 or 全校范围下显式请求的）
        resolved_teacher = decision.teacher_id
        if not resolved_teacher:
            return {
                "ok": False,
                "tool": "teacher_workload",
                "error": "教师工作量汇总需要教师身份，请用教师账号登录后再查；计算口径可以直接问。",
                "data": {"mode": "summary", "need_teacher": True, "query": query},
            }
        requested_year = int(parsed.get("year") or workload_nlu.current_year())
        year_explicit = bool(parsed.get("year_explicit"))
        workload = workload_tool.query_teacher(
            resolved_teacher, requested_year, category=parsed.get("category"),
        )
        # task-23：无年份默认当前年；当前年没有数据时回退到演示数据最新年度
        fallback_year = None
        if workload_tool.demo_projects_enabled() and not year_explicit and int((workload.get("counts") or {}).get("projects") or 0) == 0:
            seed_year = workload_nlu.latest_seed_year()
            if seed_year and seed_year != requested_year:
                fallback = workload_tool.query_teacher(
                    resolved_teacher, seed_year, category=parsed.get("category"),
                )
                if int((fallback.get("counts") or {}).get("projects") or 0) > 0:
                    workload = fallback
                    fallback_year = seed_year
        limits = workload.get("limits") or {}
        notes = _workload_limit_notes(limits)
        if fallback_year:
            notes = [
                "当前年度（" + str(requested_year) + "）暂无数据，已回退到演示数据最新年度 "
                + str(fallback_year)
            ] + notes
        citations = [_workload_citation(
            "第八条",
            "同一年同一类型的比赛第一指导老师指导项目分值计算不超过 4 项；同一作品同一年在同类竞赛中获多级奖励只计算最高级别；"
            "多位指导教师由第一指导教师分配，第一指导老师占比不得小于 40%。",
            "教师指导工作量计算规则",
        )]
        return {
            "ok": True,
            "tool": "teacher_workload",
            "data": {
                "mode": "summary",
                "query": query,
                "teacher_id": resolved_teacher,
                "year": workload.get("year"),
                "requested_year": requested_year,
                "year_fallback": fallback_year,
                "category": parsed.get("category"),
                "workload": workload,
                "limits": limits,
                "notes": notes,
                "citations": citations,
                "parse_reason": parsed.get("reason", ""),
            },
        }

    if mode == "calc":
        calc = parsed.get("calc") or {}
        result = calc.get("result") if isinstance(calc.get("result"), dict) else {}
        payload = parsed.get("payload") or {}
        if calc.get("ok") and result.get("ok"):
            citations = [_workload_citation(
                str(result.get("clause") or ""),
                str(result.get("detail") or ""),
                str(result.get("table_id") or "工作量计分表"),
            )]
            return {
                "ok": True,
                "tool": "teacher_workload",
                "data": {
                    "mode": "calc",
                    "query": query,
                    "payload": payload,
                    "base": result,
                    "citations": citations,
                    "notes": _workload_limit_notes(workload_tool.rules().get("rules") or {}),
                    "tried": calc.get("tried") or [],
                    "parse_reason": parsed.get("reason", ""),
                },
            }
        return {
            "ok": False,
            "tool": "teacher_workload",
            "error": str(result.get("error") or "无法匹配工作量分值表，请补充级别、奖项或竞赛类型"),
            "data": {
                "mode": "calc",
                "query": query,
                "payload": payload,
                "base": result,
                "options": result.get("options") or [],
                "citations": [],
                "tried": calc.get("tried") or [],
            },
        }

    # rules / unknown：返回计算口径说明（不需要教师身份）
    topics = parsed.get("topics") or ["overview"]
    items = _workload_rule_items(topics)
    citations = [_workload_citation(item.get("clause"), item.get("text"), item.get("title")) for item in items]
    return {
        "ok": True,
        "tool": "teacher_workload",
        "data": {
            "mode": "rules",
            "query": query,
            "topics": topics,
            "items": items,
            "citations": citations,
            "notes": _workload_limit_notes(workload_tool.rules().get("rules") or {}),
            "clarify": mode == "unknown",
            "parse_reason": parsed.get("reason", ""),
        },
    }


def _execute_policy_guidance(args: dict, teacher_id: str, role: str) -> dict:
    from policy.guidance import generate_guidance

    task = str(args.get("task") or args.get("query") or "")
    context = args.get("context") if isinstance(args.get("context"), dict) else {}
    context = dict(context)
    context.setdefault("role", role)
    if teacher_id:
        context.setdefault("teacher_id", teacher_id)
    guidance = generate_guidance(task, context)
    return {"ok": True, "tool": "policy_guidance", "data": guidance}


def execute(name: str, args: dict | None, student_id: str, *,
            teacher_id: str = "", role: str = "student",
            scope: str = "", college: str = "") -> dict:
    """执行工具，返回统一结构 {ok, tool, data|error}。

    scope / college 带默认值保持向后兼容（老调用方不传时按"非全校"处理，
    也就是更严格的一侧；绝不能让漏传变成放权）。
    """
    args = args or {}
    try:
        if name == "sutuo_calc":
            item_id = str(args.get("item_id") or "")
            if item_id not in sutuo_tool.ITEMS:
                return {
                    "ok": False,
                    "tool": name,
                    "error": "未知的素拓条目：" + (item_id or "（空）") + "，请从条目清单中选择",
                }
            params = args.get("params") or {}
            result = sutuo_tool.calc_item(item_id, params)
            legacy = diff_tool.score_for(item_id, params)
            if legacy and legacy.get("old") is not None:
                result["legacy"] = {
                    "old": legacy["old"],
                    "delta": legacy.get("delta"),
                    "old_basis": (legacy.get("basis") or {}).get("old", ""),
                    "scenario": legacy.get("scenario", ""),
                }
            return {"ok": True, "tool": name, "data": result}

        if name == "sutuo_diagnose":
            if not student_id:
                return {"ok": False, "tool": name, "error": "未登录，无法读取个人素拓记录"}
            records = repo.get_sutuo_records(student_id)
            student = repo.get_student(student_id) or {}
            diag = sutuo_tool.diagnose(records, student.get("edu_type", "本科"))
            plan = sutuo_tool.plan_remaining(records, student.get("edu_type", "本科"))
            return {"ok": True, "tool": name, "data": {"diagnosis": diag, "plan": plan}}

        if name == "academic_progress":
            if not student_id:
                return {"ok": False, "tool": name, "error": "未登录，无法读取个人成绩"}
            return {"ok": True, "tool": name, "data": academic_tool.progress(student_id)}

        if name == "process_guide":
            return {"ok": True, "tool": name, "data": process_tool.guide(args.get("query", ""))}

        if name == "knowledge_search":
            return {"ok": True, "tool": name, "data": knowledge_tool.search(args.get("query", ""))}

        if name == "policy_diff":
            return {"ok": True, "tool": name, "data": policy_diff(args.get("query", ""))}

        if name == "teacher_workload":
            return _execute_teacher_workload(
                args, teacher_id, role=role, scope=scope, college=college,
            )

        if name == "policy_guidance":
            return _execute_policy_guidance(args, teacher_id, role)

        return {"ok": False, "tool": name, "error": f"未知工具：{name}"}
    except ValueError as exc:  # 参数非法（例如奖项写错）
        return {"ok": False, "tool": name, "error": str(exc)}
    except Exception as exc:  # noqa: BLE001 - 工具异常不应打断对话
        return {"ok": False, "tool": name, "error": f"工具执行失败：{exc}"}


def catalog_for_prompt(limit: int | None = None) -> str:
    """把**全量**活动清单压成结构化文本，供模型填 item_id。

    历史教训：这里曾经写死 limit=24，而规则库有 37 个条目，导致第 25~37 条
    （读书笔记、整个社会实践模块）对模型完全不可见，模型只能往最像的条目上
    "就近归类"——这是"板块答错"的直接原因。现在默认全量下发，limit 仅供调试。
    """
    items = sutuo_tool.catalog()
    if limit:
        items = items[:limit]
    lines: list[str] = []
    for module_key, module in sutuo_tool.MODULES.items():
        group = [it for it in items if it["module"] == module_key]
        if not group:
            continue
        lines.append("")
        lines.append(f"【{module['name']}·{module.get('attachment', '')}】")
        for it in group:
            lines.append("- " + sutuo_matcher.describe_item(it["id"]))

    rules = sutuo_tool._RULES.get("global_rules") or {}
    picked = [rules[k] for k in ("accumulate", "material_truth") if k in rules]
    if picked:
        lines.append("")
        lines.append("【通用规则】")
        for rule in picked:
            lines.append("- " + rule.get("clause", "") + "：" + rule.get("text", ""))

    team = sutuo_tool.TEAM
    share = sutuo_tool.SHARE
    lines.append("")
    lines.append(
        "【团队系数】负责人 ×{0}、核心成员 ×{1}、一般成员 ×{2}；"
        "校级及以上个人实得不低于 {3} 分。".format(
            team.get("负责人"), team.get("核心成员"), team.get("一般成员"), team.get("floor")
        )
    )
    lines.append(
        "【作者折算】第 1 位按原分值、第 N 位按 1/N，仅认定前 {0} 名，"
        "折算后低于 {1} 分按 {1} 分计。".format(share.get("max_rank"), share.get("floor"))
    )
    return "\n".join(lines).strip()
