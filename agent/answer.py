# -*- coding: utf-8 -*-
"""离线回答模板：没有大模型时，把工具结果直接渲染成可读的中文回答。

这些模板保证：数字一定来自代码计算，引用一定来自真实检索结果，
即使现场断网也能完整演示"意图 → 工具 → 结果 → 建议"的闭环。
"""
from __future__ import annotations

from agent.prompts import FALLBACK_NO_HIT, smalltalk_answer


def _n(x) -> str:
    """数字格式化：整数不带小数点；None 显示为破折号（2026 版不少字段是空值）。"""
    if x is None:
        return "—"
    try:
        f = float(x)
    except (TypeError, ValueError):
        return str(x)
    return f"{f:g}"


def format_citations(citations: list[dict]) -> str:
    if not citations:
        return ""
    lines = ["\n📚 参考来源："]
    for i, c in enumerate(citations, 1):
        lines.append(f"[资料{i}]《{c['source']}》· {c['heading']}")
    return "\n".join(lines)


# ---------------- 单项学分计算 ----------------

_PARAM_LABELS = {
    "level": "级别",
    "award": "奖项",
    "hours": "时长",
    "times": "次数",
    "option": "档位",
    "grade": "职务类别",
    "appraisal": "考核结果",
    "rank": "作者排名",
    "role": "团队角色",
    "team_role": "团队角色",
    "full_year": "任职满一年",
}


def _param_text(params: dict) -> str:
    """参数转人话：作者排名要说"第 2 作者"，团队角色要说"核心成员"。"""
    parts = []
    for key, value in params.items():
        if key in ("item_id",) or value in (None, "", 0):
            continue
        if key == "rank":
            parts.append(f"作者排名：第 {int(value)} 作者")
        elif key in ("role", "team_role"):
            parts.append(f"团队角色：{value}")
        elif key == "full_year":
            parts.append("任职满一年" if value else "任职未满一学年")
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            parts.append(f"{_PARAM_LABELS.get(key, key)}：{_n(value)}")
        else:
            parts.append(f"{_PARAM_LABELS.get(key, key)}：{value}")
    return "、".join(parts)


def _team_hint(result: dict) -> str:
    """团队赛事没给角色时，把三档系数一次列清楚，避免学生按全额自估。"""
    from tools import sutuo_tool

    params = result.get("params") or {}
    item = sutuo_tool.ITEMS.get(result.get("item_id", "")) or {}
    if not item.get("team") or params.get("role"):
        return ""
    team = sutuo_tool.TEAM
    base = result.get("credits", 0)
    try:
        base = float(base) / float(team.get("负责人") or 1)
    except (TypeError, ValueError):
        return ""
    rows = []
    for role in ("负责人", "核心成员", "一般成员"):
        ratio = team.get(role)
        if ratio is None:
            continue
        value = round(base * float(ratio), int(team.get("decimals", 1)))
        floor = float(team.get("floor") or 0)
        if floor and value < floor:
            value = floor
        rows.append(f"{role} {float(ratio):g}× = {_n(value)} 分")
    if not rows:
        return ""
    return "团队折算提示：" + "、".join(rows) + "。请按你在团队中的实际角色确认。"


def _paper_family_hint(item_id: str) -> str:
    """论文分四档，只答一档容易误导；把同族档位一次列出来。"""
    from tools import sutuo_matcher

    rows = sutuo_matcher.family_variants(item_id)
    if not rows:
        return ""
    parts = []
    for row in rows:
        mark = "（就是你问的这档）" if row.get("selected") else ""
        parts.append(f"{row['name'].replace('发表论文', '').strip('（）')} 第一作者 {_n(row.get('first_author'))} 分{mark}")
    return "同组档位对照：" + "；".join(parts) + "。按刊物级别取其一，不重复计分。"


def render_sutuo_calc(result: dict) -> str:
    params = result.get("params") or {}
    name = result.get("name", "")
    module_name = result.get("module_name", "")
    clause = result.get("clause", "")
    credits = result.get("credits", 0)

    path = " › ".join(x for x in (module_name, name, clause) if x)
    lines = [f"**{path}**", ""]
    if credits and credits > 0:
        lines.append(f"本次可记 **{_n(credits)} 学分**。")
    else:
        lines.append("这一情形在该条款下**不计学分**。")

    param_text = _param_text(params)
    if param_text:
        lines.append(f"适用情形：{param_text}")

    detail = result.get("detail") or ""
    if params.get("rank") and int(params.get("rank") or 1) > 1 and detail.startswith("第一作者"):
        detail = "基准档：" + detail
    if detail:
        lines.append(f"计分依据：{detail}")
    if result.get("note"):
        lines.append(f"注意：{result['note']}")

    hint = _team_hint(result)
    if hint:
        lines.append("\n" + hint)
    family = _paper_family_hint(result.get("item_id", ""))
    if family:
        lines.append("\n" + family)

    legacy = result.get("legacy")
    if legacy:
        old = legacy.get("old")
        old_text = "不予认定" if old is None else f"{_n(old)} 学分"
        tail = ""
        try:
            delta = float(credits) - float(old)
        except (TypeError, ValueError):
            delta = None
        if delta is not None and abs(delta) > 1e-9:
            tail = f"，比旧办法{'多' if delta > 0 else '少'} {_n(abs(delta))} 学分"
        elif delta is not None:
            tail = "，与旧办法持平"
        lines.append(
            f"\n**新旧口径对照**：同一情形在 2026 年修订前按旧办法记 **{old_text}**{tail}"
            f"（旧依据：{legacy.get('old_basis', '')}）。"
        )

    lines.append("\n想算别的活动，直接说清是哪一类、什么级别或做了多少；登录后还能看该模块还差多少分。")
    return "\n".join(lines)


def _candidate_entries(candidates: list, limit: int = 3) -> list[dict]:
    """把物品候选元组统一成 {item_id, name, module}，供"你是指哪一项"渲染。

    标准结构是 (score, item_id)；旧版别名分支/历史会话 meta 可能存成
    (item_id, score)。这里按第一个元素的类型兼容两种顺序，并跳过无法识别的
    条目，避免把 1.0 这样的分数当成条目名展示给用户。
    """
    from tools import sutuo_matcher

    rows: list[dict] = []
    for entry in candidates or []:
        try:
            first, second = entry
        except (TypeError, ValueError):
            continue
        item_id = first if isinstance(first, str) else second
        item = sutuo_matcher.ITEMS.get(item_id) if isinstance(item_id, str) else None
        if not item:
            continue
        module = (sutuo_matcher.MODULES.get(item.get("module", "")) or {}).get("name", "")
        rows.append({"item_id": item_id, "name": item.get("name", item_id), "module": module})
        if len(rows) >= limit:
            break
    return rows


def render_calc_clarify(result: dict, meta: dict | None = None) -> str:
    """算分失败时的"确认式追问"：说清差什么、可选值有哪些、候选是哪几项。

    比"没识别出来，请重试"有用得多：用户能直接挑一个条目或补一个级别。
    """
    from tools import sutuo_matcher

    result = result or {}
    meta = meta or {}
    item_id = result.get("item_id") or meta.get("item_id") or ""
    missing = result.get("missing") or meta.get("missing") or []
    lines: list[str] = []

    if item_id and item_id in sutuo_matcher.ITEMS:
        name = sutuo_matcher.item_name(item_id)
        lines.append(f"要算「{name}」，我还需要你补一项信息：")
        for slot in missing:
            lines.append(f"- {sutuo_matcher.slot_label(slot)}")
        options = sutuo_matcher.options_text(item_id)
        if options:
            lines.append(f"\n可选档位：{options}")
    else:
        candidates = result.get("candidates") or meta.get("candidates") or []
        family = sutuo_matcher.candidates_family(candidates)
        if family:
            lines.append("论文要按刊物级别分档算，你是哪一档？（第 N 作者按 1/N 折算，最多认定前 6 名）")
            for i, row in enumerate(family, 1):
                print_name = row["name"].replace("发表论文", "").strip("（）")
                lines.append(f"{i}. {print_name} —— 第一作者 {_n(row.get('first_author'))} 分")
        else:
            entries = _candidate_entries(candidates)
            if entries:
                lines.append("这句话我没能对上具体的素拓条目，你是指下面哪一项？")
                for i, entry in enumerate(entries, 1):
                    lines.append(f"{i}. 「{entry['name']}」（{entry['module']}）")
            else:
                lines.append("这句话我没能对上具体的素拓条目，可以说活动全称或类别，我再帮你算。")

    lines.append(
        "\n也可以直接这样说：\n"
        "> 我在省级数学建模竞赛拿了二等奖，能加多少素拓分？\n"
        "> 写了一篇读书笔记（评定合格），能加几分？\n"
        "> 核心刊物论文的第二作者，能拿多少分？"
    )
    return "\n".join(lines)


# ---------------- 素拓诊断 ----------------

def render_sutuo_diag(diag: dict, plan: dict | None = None) -> str:
    lines = [
        f"**素质拓展学分体检**（{diag.get('edu_type', '本科')}）",
        f"- 已获：**{_n(diag.get('total_earned'))}** 学分 / 要求 **{_n(diag.get('total_required'))}** 学分",
        f"- 结论：{diag.get('verdict', '')}",
        "",
        "| 模块 | 已获 | 参考建议 | 缺口 |",
        "| --- | --- | --- | --- |",
    ]
    for m in diag.get("modules", []):
        # 2026 版取消模块最低分，required 为 None；这里展示"规划参考值"，不能显示成 None
        lines.append(
            f"| {m['name']} | {_n(m['earned'])} | {_n(m.get('suggested')) or '—'} | {_n(m['gap'])} |"
        )

    if diag.get("strict_ok"):
        lines.append("\n三个模块都已达标，按最低要求可以顺利认定。")
    else:
        lines.append(f"\n还差 **{_n(diag.get('total_gap'))}** 学分，需要尽快补。")

    # 模块均衡只作为**规划建议**输出，不再当作达标判据。
    # 旧实现这里有一个 elif cross_ok 分支，写着"按第八条模块互补原则上可以认定"；
    # 2026 年修订版已取消模块最低分，那条口径既过时、又与 strict_ok 完全重复
    # （当时 cross_ok 就是 strict_ok 的复制品），分支实际上永远走不到，属于死代码。
    # 现在统一：达标与否只看 total_gap；模块分布不均衡时只给一条规划提示。
    if diag.get("strict_ok") and not diag.get("balanced", True):
        lines.append(
            "\n📌 规划建议：总学分已修满，但模块分布不均衡。"
            "2026 年修订版只看总学分，模块分布**不影响认定**，这里只作为下学期规划的参考。"
        )

    if plan and plan.get("plan"):
        lines.append("\n**最短补救路径（任选其一即可）**")
        for item in plan["plan"]:
            lines.append(f"\n> {item['module_name']}还差 {_n(item['gap'])} 分：")
            for opt in item["options"][:3]:
                lines.append(
                    f"> - {opt['name']} × {opt['times']} 次 ≈ {_n(opt['subtotal'])} 分"
                    f"（每次 {_n(opt['credits_each'])} 分{('，' + opt['clause']) if opt.get('clause') else ''}）"
                )
        if plan.get("note"):
            lines.append(f"\n{plan['note']}")

    lines.append(
        "\n依据：2026 年修订版第十一条（素拓学分最迟于毕业前一个学期期末前修满，未修满无法毕业）；"
        "附件 1/2/3 第三条（同一作品参加多项比赛可累计，每项按最高获奖等级计分）。"
        "该版已取消模块最低分，表中\"参考建议\"只用于规划，不是达标门槛。"
    )
    return "\n".join(lines)


# ---------------- 学业进度 ----------------

def render_progress(data: dict) -> str:
    if not data.get("found"):
        return f"暂时查不到你的数据：{data.get('reason', '未知原因')}"

    stu = data["student"]
    cred = data["credits"]
    lines = [
        f"**{stu['name']}（{stu['student_id']}）的毕业资格体检**",
        f"- 专业：{stu.get('major', '')}｜年级：{stu.get('grade', '')} 级｜已完成 {stu.get('completed_semesters', 0)} 个学期",
        f"- 已修学分：**{_n(cred['passed'])} / {_n(cred['required'])}**，还差 **{_n(cred['remaining'])}** 学分",
    ]
    if not data["curriculum"].get("modules_verified"):
        lines.append("- 说明：培养方案的模块学分目前是演示用参考值，正式口径以学校最新培养方案为准。")

    lines.append("\n**毕业资格清单**")
    for item in data.get("checklist", []):
        mark = "✅" if item["ok"] else "❌"
        lines.append(f"- {mark} {item['item']}：{item['detail']}（依据：{item['source']}）")

    failed = data.get("failed_courses") or []
    if failed:
        lines.append("\n**不及格课程**")
        for c in failed:
            lines.append(f"- {c['course_name']}（{_n(c['credit'])} 学分，{c.get('term', '')}）")

    sutuo = data.get("sutuo") or {}
    if sutuo:
        lines.append(
            f"\n**素质拓展**：已获 {_n(sutuo.get('total_earned'))} / 需 {_n(sutuo.get('total_required'))}，"
            f"{sutuo.get('verdict', '')}。"
        )
        gaps = [f"{m['name']}差 {_n(m['gap'])}" for m in sutuo.get("modules", []) if m.get("gap", 0) > 0]
        if gaps:
            lines.append("模块缺口：" + "、".join(gaps) + "。")

    lines.append("\n**下一步建议**")
    if failed:
        lines.append("- 先关注补考/重修通知，把不及格课程清掉，避免影响毕业和评奖。")
    if cred["remaining"] > 0:
        lines.append("- 按培养方案核对剩余学期课程，优先保证必修课。")
    # 达标判据只认 total_gap（cross_ok 是"总学分达标但模块不均衡"，不是未达标）
    if sutuo and not sutuo.get("strict_ok"):
        lines.append("- 素拓学分未达标，可以问我\"给我一个素拓修读计划\"。")
    lines.append("- 以上为演示数据推算，正式结论以教务处、校素拓中心审核为准。")
    return "\n".join(lines)


# ---------------- 办事流程 ----------------

def render_process(result: dict) -> str:
    if not result.get("found"):
        return FALLBACK_NO_HIT

    p = result["process"]
    lines = [f"**{p['name']}**", f"- 办理部门：{p.get('department', '')}", f"- 办理时限：{p.get('duration', '')}"]
    if p.get("materials"):
        lines.append("\n**需要准备的材料**")
        for m in p["materials"]:
            lines.append(f"- {m}")
    if p.get("steps"):
        lines.append("\n**办理步骤**")
        for i, s in enumerate(p["steps"], 1):
            lines.append(f"{i}. {s}")
    if p.get("tips"):
        lines.append(f"\n💡 {p['tips']}")
    lines.append("\n以上流程整理自学校公开指南，办理前建议再核对最新通知。")
    return "\n".join(lines)


# ---------------- 制度问答 ----------------

def render_kb(rag: dict) -> str:
    if not rag.get("found"):
        return FALLBACK_NO_HIT

    reviewed = any(str(h.get("chunk_id", "")).startswith("sutuo-2026-") for h in rag.get("hits", []))
    lines = ["按2026年修订文本摘编，供平台演示核对。\n" if reviewed else "根据学校公开制度文件，相关条款如下：\n"]
    for i, hit in enumerate(rag.get("hits", [])[:3], 1):
        text = hit["text"].strip().replace("\n", "\n> ")
        lines.append(f"> **{hit['source']}** · {hit.get('heading') or '正文'}\n> {text}\n")
    lines.append("\n📚 参考来源：")
    for i, c in enumerate(rag.get("citations", []), 1):
        lines.append(f"[资料{i}]《{c['source']}》· {c['heading']}")
    lines.append("\n更具体的情况（比如你自己修了多少、能不能认定），可以登录后让我查，或到学院素拓部/教务处确认。")
    return "\n".join(lines)


def render_diff(data: dict) -> str:
    """新旧制度对照的离线渲染：两版分列，差额明确，出处标年份。"""
    if not data or data.get("mode") == "empty":
        return FALLBACK_NO_HIT

    mode = data.get("mode", "summary")
    lines: list[str] = []

    if mode in ("change", "score"):
        changes = data.get("changes") or []
        if changes:
            for i, c in enumerate(changes, 1):
                head = f"**{c['topic']}**" if i == 1 else f"**{c['topic']}（相关）**"
                lines.append(head)
                lines.append(f"- 2026 年修订前：{c['old']}")
                lines.append(f"- 2026 年修订后：{c['new']}")
                lines.append(f"- 影响：{c['impact']}")
                lines.append(f"- 条款：旧办法 {c['ref']['old']}；新办法 {c['ref']['new']}")
                lines.append("")
        scores = data.get("scores") or []
        if scores:
            lines.append("**同一情景下的新旧分值**")
            lines.append("| 情景 | 旧办法 | 新办法 | 差额 |")
            lines.append("|---|---|---|---|")
            for s in scores[:5]:
                lines.append(
                    f"| {s['scenario']} | {_score_text(s['old'])} | {_score_text(s['new'])} | {_delta_text(s['delta'])} |"
                )
            lines.append("")
    else:
        summary = data.get("summary") or {}
        lines.append("**素拓办法 2026 年修订：新旧对照**")
        lines.append(f"- 旧办法：{summary.get('old_title', '')}")
        lines.append(f"- 新办法：{summary.get('new_title', '')}")
        lines.append(f"- 效力衔接：{summary.get('supersede', '')}")
        lines.append(
            f"- 目前已整理 **{summary.get('change_count', 0)} 处实质性变化** 与 "
            f"**{summary.get('score_count', 0)} 组同情景算例**。"
        )
        raised = summary.get("raised") or []
        lowered = summary.get("lowered") or []
        dropped = summary.get("no_longer_recognized") or []
        if raised or lowered:
            lines.append("\n**分值变化最明显的几项**")
            for s in raised[:3]:
                lines.append(f"- 上调：{s['scenario']} 从 {_score_text(s['old'])} 变为 {_score_text(s['new'])}")
            for s in lowered[:3]:
                lines.append(f"- 下调：{s['scenario']} 从 {_score_text(s['old'])} 变为 {_score_text(s['new'])}")
            for s in dropped[:2]:
                lines.append(f"- 不再认定：{s['scenario']}（{s['basis']['new']}）")
        topics = summary.get("topics") or []
        if topics:
            shown = "、".join(topics[:10])
            more = f"等 {len(topics)} 项" if len(topics) > 10 else ""
            lines.append(f"\n**已整理的条目**：{shown}{more}")
        if summary.get("transition"):
            lines.append(f"\n**过渡期口径**：{summary['transition']}")
        lines.append("\n可以直接问具体项目，例如「学生干部任职不满一年还加不加分」「三大赛国家级一等奖现在多少分」。")

    lines.append("以上对照采用开源示例的两版规则，演示结果仅供操作核对。")
    return "\n".join(lines).strip()


def _score_text(value) -> str:
    if value is None:
        return "不予认定"
    return _n(value)


def _delta_text(value) -> str:
    if value is None:
        return "—"
    try:
        v = float(value)
    except (TypeError, ValueError):
        return "—"
    if v == 0:
        return "持平"
    return f"{v:+g}"


def render_smalltalk() -> str:
    return smalltalk_answer()

# ---------------- 教师指导工作量（B2 / 契约 §4.2） ----------------

_WORKLOAD_CATEGORY_LABELS = {
    "high_breakthrough": "高质量突破性",
    "high_excellent": "高质量优秀",
    "general": "一般性",
}

_EXCLUDED_REASON_LABELS = {
    "duplicate_work": "同作品重复（只计最高）",
    "first_advisor_cap": "超 4 项上限",
    "invalid_share": "分配比例不合法",
    "not_awarded": "未获奖/未结题",
    "table_missing": "分值表未匹配",
}


def _citation_block(citations: list[dict] | None) -> list[str]:
    """引用清单：编号与 citations 顺序一一对应（[资料N]）。"""
    if not citations:
        return []
    lines = ["\n📚 参考来源："]
    for index, citation in enumerate(citations, 1):
        heading = citation.get("heading") or "正文"
        clause = citation.get("clause") or ""
        tail = "（" + clause + "）" if clause else ""
        lines.append(f"[资料{index}]《{citation.get('source', '')}》· {heading}{tail}")
    return lines


def _render_workload_summary(data: dict) -> str:
    workload = data.get("workload") or {}
    counts = workload.get("counts") or {}
    rows = workload.get("rows") or []
    lines = [
        "**教师指导工作量汇总｜" + str(workload.get("teacher_id") or "") + " · "
        + str(workload.get("year") or "") + " 年" + "**",
        "",
        "- 合计工作量：**" + _n(workload.get("total")) + " 分**"
        + "（计入 " + _n(counts.get("counted")) + " 项 / 共 " + _n(counts.get("projects")) + " 项）",
        "- 高质量成果：**" + _n(workload.get("high_quality_total")) + " 分**；一般性成果：**"
        + _n(workload.get("general_total")) + " 分**",
    ]
    category = _WORKLOAD_CATEGORY_LABELS.get(str(data.get("category") or ""))
    if category:
        lines.insert(2, "- 统计口径：" + category + "成果")

    if rows:
        lines.append("")
        lines.append("| 项目 | 类别 | 级别/奖项 | 基准分 | 比例 | 实得 | 状态 |")
        lines.append("| --- | --- | --- | --- | --- | --- | --- |")
        for row in rows[:12]:
            level_award = " / ".join(part for part in (row.get("level"), row.get("award")) if part) or "—"
            eligible = row.get("eligible")
            status = "计入" if eligible else ("剔除：" + _EXCLUDED_REASON_LABELS.get(
                str(row.get("excluded_reason") or ""), str(row.get("excluded_reason") or "剔除")
            ))
            lines.append(
                "| " + str(row.get("title") or "—") + " | "
                + _WORKLOAD_CATEGORY_LABELS.get(str(row.get("category") or ""), str(row.get("category") or ""))
                + " | " + level_award + " | " + _n(row.get("base_points")) + " | "
                + _n(row.get("share")) + " | " + _n(row.get("points")) + " | " + status + " |"
            )
        excluded_count = counts.get("excluded")
        if excluded_count:
            lines.append(
                "\n另有 " + _n(excluded_count) + " 项被剔除（同作品去重、超上限或分配比例不合法），"
                "明细保留在 rows 里供老师核对。"
            )

    notes = data.get("notes") or []
    if notes:
        lines.append("\n**计算口径提醒**")
        for note in notes:
            lines.append("- " + str(note))

    lines.extend(_citation_block(data.get("citations")))
    return "\n".join(lines).strip()


def _render_workload_calc(data: dict) -> str:
    base = data.get("base") or {}
    payload = data.get("payload") or {}
    lines: list[str] = ["**教师指导工作量分值**", ""]
    if base.get("ok"):
        lines.append(
            "- 基准工作量：**" + _n(base.get("base_points")) + " 分**"
            + "（" + str(base.get("table_id") or "工作量表") + "）"
        )
        lines.append("- 计分依据：" + str(base.get("detail") or ""))
        applied = []
        for key, label in (("level", "级别"), ("award", "奖项"), ("rank", "名次"),
                           ("service_years", "指导年数"), ("team_level", "团队级别")):
            if payload.get(key) not in (None, ""):
                applied.append(label + "：" + str(payload[key]))
        if applied:
            lines.append("- 适用参数：" + "、".join(applied))
        lines.append("\n分配提示：多位指导教师按指导顺序分配，实际个人分值以分配比例与年度汇总为准。")
    else:
        lines.append("- 暂未能匹配分值表：" + str(base.get("error") or data.get("error") or "缺少参数"))
        options = base.get("options") or data.get("options") or []
        if options:
            lines.append("\n可以按下面这些档位补充信息后重问：")
            for option in options[:8]:
                lines.append("- " + str(option))
        else:
            lines.append("\n请补充竞赛级别、奖项（或项目类型、结题情况）后再试。")
    notes = data.get("notes") or []
    if notes:
        lines.append("\n**计算口径提醒**")
        for note in notes:
            lines.append("- " + str(note))
    lines.extend(_citation_block(data.get("citations")))
    return "\n".join(lines).strip()


def _render_workload_rules(data: dict) -> str:
    items = data.get("items") or []
    lines = ["**教师指导工作量计算口径**", ""]
    if not items:
        lines.append("暂时没有可展开的规则条目，可以直接问「国家级创新大赛金奖多少工作量分」这类具体问题。")
    for item in items:
        head = "**" + str(item.get("title") or "规则") + "**"
        clause = str(item.get("clause") or "")
        if clause:
            head += "（" + clause + "）"
        lines.append(head + "：" + str(item.get("text") or ""))
        lines.append("")
    notes = data.get("notes") or []
    if notes:
        lines.append("**补充提醒**")
        for note in notes:
            lines.append("- " + str(note))
    if data.get("clarify"):
        lines.append("\n如果是要算某一项的具体分值，请补充：竞赛/项目类型、级别、奖项（大创类说明是否结题）。")
    lines.extend(_citation_block(data.get("citations")))
    return "\n".join(lines).strip()


def render_workload(data: dict) -> str:
    """教师指导工作量离线模板（数字全部来自 workload_tool 的结构化结果）。"""
    data = data if isinstance(data, dict) else {}
    mode = str(data.get("mode") or "rules")
    if mode == "summary":
        return _render_workload_summary(data)
    if mode == "calc":
        return _render_workload_calc(data)
    return _render_workload_rules(data)


# ---------------- 教师工作指引（B2 / 契约 §3.3、§4.2） ----------------

def render_guidance(data: dict) -> str:
    """工作指引离线模板：步骤/材料/时限/风险 + 条款引用。"""
    data = data if isinstance(data, dict) else {}
    title = str(data.get("title") or "教师工作指引")
    audience = str(data.get("audience") or "教师 / 二级单位工作人员")
    lines = ["**" + title + "**", "- 适用对象：" + audience]
    deadline = data.get("deadline")
    if deadline:
        lines.append("- 关键时限：" + str(deadline))

    steps = data.get("steps") or []
    if steps:
        lines.append("\n**办理步骤**")
        for index, step in enumerate(steps, 1):
            head = str(index) + ". **" + str(step.get("title") or "") + "**"
            detail = str(step.get("detail") or "").strip()
            if detail:
                head += "：" + detail
            lines.append(head)
            step_deadline = step.get("deadline")
            if step_deadline:
                lines.append("   - 时限：" + str(step_deadline))
            materials = step.get("materials") or []
            if materials:
                lines.append("   - 材料：" + "、".join(str(item) for item in materials))
            if step.get("clause_refs"):
                lines.append("   - 依据：见下方参考来源")
    else:
        lines.append("\n暂未生成具体步骤，可换个说法再问一次（例如「大创结题需要什么材料」）。")

    risks = data.get("risks") or []
    if risks:
        lines.append("\n**风险提示**")
        for risk in risks:
            lines.append("- " + str(risk))

    warnings = data.get("warnings") or []
    if warnings:
        lines.append("\n> 说明：" + "；".join(str(item) for item in warnings[:3]))
    lines.extend(_citation_block(data.get("citations")))
    return "\n".join(lines).strip()

