# -*- coding: utf-8 -*-
"""教师工作台引擎：把素拓申报的审核工作变成可复算、可追溯的规则校验。

三个能力都建立在同一套 2026 版规则库上（config/rules/sutuo_rules.json）：
1. 单据初审：一行一条申报，逐条比对规则，输出通过/退回/待核 + 条款依据；
2. 班级概况：按学生汇总学分与预警等级；
3. 审批回复：按校验结果生成可直接发给学生的中文说明。

设计原则：**所有分值由 sutuo_tool 复算，不接受申报里手填的分数**。
学生填 3 分、规则算是 2 分，就以 2 分计并在提示里说明差距。
"""
from __future__ import annotations

import difflib
import re

from tools import diff_tool, sutuo_matcher, sutuo_tool

# 活动名称与规则条目名的最低匹配分：**唯一真相在 tools/sutuo_matcher.MATCH_MIN**。
# 这里不再另存一份常量——学生端与教师端曾各写一个阈值，改一边另一边不变就会
# 出现"学生自查能算、老师初审说认不出"的口径分裂。
_MATCH_MIN = sutuo_matcher.MATCH_MIN

# ---------------------------------------------------------------- 预警阈值
# 按"缺口占总要求的比例"判级，而不是写死绝对分：本科要求 4 分、专插本只要 1.5 分，
# 同一个"差 1 分"对两者意义完全不同（专插本差 1 分已经占 67%）。
# 需要按培养类型调整时**只改这几个常量**，不要去改 class_overview 里的判断。
WATCH_GAP_RATIO = 0.25      # 缺口 ≤ 25% 且挂科 ≤ 1 门 -> 关注
RISK_GAP_RATIO = 0.50       # 缺口 ≥ 50%（或挂科 ≥ 3 门）-> 重点预警
WATCH_FAILED_MAX = 1        # 关注档允许的最多挂科门数
RISK_FAILED_MIN = 3         # 直接升级为预警的挂科门数

# 申报单里可能的列名（老师的 Excel 五花八门，做同义词归一）
_COLUMN_ALIASES = {
    "student_id": ["学号", "学生学号", "student_id", "sid"],
    "name": ["姓名", "学生姓名", "name"],
    "item": ["活动名称", "项目", "素拓项目", "活动", "item", "项目名称"],
    "module": ["模块", "类别", "所属模块", "module"],
    "level": ["级别", "等级", "level"],
    "award": ["奖项", "名次", "获奖情况", "award", "奖项等级"],
    "role": ["角色", "团队角色", "role", "本人角色"],
    "rank": ["排名", "作者排名", "名次序号", "rank", "第几作者"],
    "hours": ["时长", "小时", "志愿时长", "hours", "服务时长"],
    "times": ["次数", "参与次数", "times"],
    "credits": ["申报学分", "学分数", "credits", "申请学分", "分值"],
    "term": ["学期", "term", "所属学期"],
    "evidence": ["证明材料", "材料", "佐证材料", "evidence", "附件"],
}

_MODULE_WORDS = {
    "academic": ["学术科技", "专业技能", "学术", "竞赛", "论文", "专利", "证书"],
    "arts": ["文化艺术", "体育", "文艺", "艺术", "体育竞技"],
    "practice": ["社会实践", "志愿服务", "志愿", "实践", "公益", "干部"],
}

_SEVERITY = {"pass": 0, "warn": 1, "reject": 2}

# 口语 → 规则条目。规则库里的名字是制度原文的写法，申报表里几乎不会照抄，
# 所以补一层常见叫法；命中即直接确定条目，不再走相似度。
_SYNONYMS = sutuo_matcher.SYNONYMS  # 兼容旧引用：别名表统一维护在 tools/sutuo_matcher.py


def normalize_columns(headers: list[str]) -> dict[str, str]:
    """把表头映射到内部字段名；返回 {原始列名: 内部字段}。"""
    mapping = {}
    for header in headers:
        key = str(header or "").strip()
        low = key.lower()
        for field, aliases in _COLUMN_ALIASES.items():
            if any(low == a.lower() or a.lower() in low for a in aliases):
                mapping[key] = field
                break
    return mapping


def _guess_item(text: str, module: str = "") -> tuple[str, float, list[tuple[str, float]]]:
    """按活动名称猜 item_id：统一走 tools/sutuo_matcher（与学生端同一套别名）。

    返回 (最佳条目, 分数, 前几名候选)；认不出来时条目为空，交给老师人工归类。
    宁可空着也不瞎归——归错比不归更难查，而且会和学生的自查结果打架。
    """
    match = sutuo_matcher.resolve_item(text or "", module)
    if not match["item_id"]:
        return "", match["score"], match["candidates"]
    return match["item_id"], match["score"], match["candidates"]


def _candidate_rows(candidates: list) -> list[dict]:
    """把 sutuo_matcher 的候选元组整理成 {item_id, name, score}。

    resolve_item 的相似度分支返回 [(score, item_id)]，但历史别名分支返回
    [(item_id, score)]（tools/sutuo_matcher.py resolve_item 的别名分支）。
    这里按第一个元素的类型兼容两种顺序，并跳过无法识别的条目：
    无论申报写得多么不规范，check_row 都必须能返回结果而不是抛 KeyError/500。
    """
    rows: list[dict] = []
    for entry in candidates or []:
        try:
            first, second = entry
        except (TypeError, ValueError):
            continue
        if isinstance(first, str):
            item_id, score = first, second       # 别名分支 (item_id, score)
        else:
            score, item_id = first, second       # 标准结构 (score, item_id)
        if not isinstance(item_id, str):
            continue
        item = sutuo_tool.ITEMS.get(item_id)
        if not item:
            continue
        try:
            score_value = float(score)
        except (TypeError, ValueError):
            score_value = 0.0
        rows.append({
            "item_id": item_id,
            "name": item.get("name", item_id),
            "score": score_value,
        })
    return rows


def _module_of_text(text: str) -> str:
    for module, words in _MODULE_WORDS.items():
        if any(w in (text or "") for w in words):
            return module
    return ""


def _num(value, default=None):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _fallback_level_table(item_id: str, level) -> tuple[str, dict | None]:
    """申报级别不在该分值表里时，换到覆盖该级别的相近条目。

    返回 (最终条目 id, 切换说明)；不切换时说明为 None。

    这张映射表**不再由 review 自己维护**：旧实现在这里写死了一份
    `_MATRIX_FALLBACK`，只覆盖学科竞赛；而学生端 sutuo_matcher 另有一处
    "arts_competition 校级/院级 -> arts_other_competition" 的切换。两边不一致的后果是：
    同一份文化艺术类申报，学生自查能算分、老师初审说认不出。现在统一由
    tools/sutuo_tool.MATRIX_FALLBACK 提供，教师端只是薄封装。
    """
    return sutuo_tool.resolve_matrix_item(item_id, str(level or "").strip())


# 计量型条目缺槽位时的说明文案：统一到一处，测试与前端提示都用同一句
_SLOT_REASONS = {
    "hours": "缺少时长（按小时计分的条目必须填写申报时长）",
    "times": "缺少次数（按次计分的条目必须填写申报次数）",
    "tier": "缺少档位数量（该条目按数量分档计分，必须填写时长或次数）",
}


def _positive(value) -> float | None:
    """解析成 >0 的数；空值/0/负数/非数字一律视为"缺失"。"""
    number = _num(value)
    if number is None or number <= 0:
        return None
    return number


def _numeric_slot_error(kind: str, params: dict) -> str:
    """校验计量型条目的数值槽位存在且 > 0；不合法时返回中文理由。

    旧实现对 per_time 用 `data.get("times") or 1` 兜底成 1 次，对 per_hours 用
    _num(0) 兜底成 0 小时——两种都是**静默得出一分**：申报表漏填和真实填了 1 次
    在结果里无法区分，老师看不出问题，学生也不知道要补哪一列。
    这里改成显式拒绝，理由写清缺的是哪一项。
    """
    if kind == "per_hours":
        if _positive(params.get("hours")) is None:
            return _SLOT_REASONS["hours"]
        return ""
    if kind == "per_time":
        if _positive(params.get("times")) is None:
            return _SLOT_REASONS["times"]
        return ""
    if kind == "tier":
        if _positive(params.get("hours")) is None and _positive(params.get("count")) is None:
            return _SLOT_REASONS["tier"]
        return ""
    if kind == "cadre":
        # 职务档位与考核结果是双必填：旧实现默认"称职"，等于替学生把考核结论填了
        if not str(params.get("grade") or "").strip():
            return "缺少职务档位（如 校级C / 院级D）"
        if not str(params.get("appraisal") or "").strip():
            return "缺少考核结果（优秀 / 称职 / 不称职）"
        return ""
    return ""


def check_row(row: dict, module_map: dict[str, str] | None = None) -> dict:
    """校验一条申报，返回结构化结论。

    单条调用时（没有外部表头映射）按本行的列名现场归一，否则中文列会被整行丢掉。
    """
    if module_map is None:
        module_map = normalize_columns(list(row.keys()))
    data = {}
    for raw_key, value in row.items():
        field = module_map.get(raw_key)
        if field:
            data[field] = value

    raw_item = str(data.get("item") or "").strip()
    declared = _num(data.get("credits"))
    module = _module_of_text(str(data.get("module") or "")) or _module_of_text(raw_item)
    item_id, match_score, candidates = _guess_item(raw_item, module)
    # 申报写了志愿时长，说明是注册志愿者的按小时计分，而不是"非注册活动参加者"
    if item_id == "practice_volunteer_nonreg" and _num(data.get("hours")) is not None:
        item_id = "practice_volunteer"

    result = {
        "student_id": str(data.get("student_id") or "").strip(),
        "name": str(data.get("name") or "").strip(),
        "item_text": raw_item,
        "item_id": item_id,
        "module": module,
        # 学期参与去重：同一学生同一项目跨学期是两次真实成果，不该被判"重复申报"
        "term": str(data.get("term") or "").strip(),
        "declared": declared,
        "credits": None,
        "legacy_credits": None,
        "verdict": "reject",
        "reasons": [],
        "clause": "",
        "detail": "",
        "proof": "",
        "match_score": match_score,
        # resolve_item 的候选是 (score, item_id)；按实际结构解包并统一成
        # {item_id, name, score}，避免把 score 当成 item_id 去查表导致 500。
        "candidates": _candidate_rows(candidates),
    }

    if not item_id:
        near = "、".join(f"{c['name']}（{c['score']:.2f}）" for c in result["candidates"])
        result["reasons"].append(
            f"活动名称「{raw_item or '(空)'}」无法确定对应计分条目"
            + (f"，最接近的是：{near}，请人工指定" if near else "，需人工确认归类")
        )
        return result

    item = sutuo_tool.ITEMS[item_id]
    result["clause"] = item.get("clause", "")
    result["proof"] = item.get("proof", "")

    params: dict = {}
    if item["type"] == "matrix":
        if data.get("level"):
            params["level"] = str(data["level"]).strip()
        if data.get("award"):
            params["award"] = str(data["award"]).strip()
    elif item["type"] in ("level", "rank", "option"):
        for field in ("award", "level", "item"):
            if data.get(field):
                params["option"] = str(data[field]).strip()
                break
        if data.get("rank"):
            params["rank"] = str(data["rank"]).strip()
    elif item["type"] == "tier":
        if data.get("hours") is not None:
            params["hours"] = data["hours"]
        elif data.get("times") is not None:
            params["count"] = data["times"]
    elif item["type"] == "per_hours":
        params["hours"] = data.get("hours")
    elif item["type"] == "per_time":
        # 不再 or 1 兜底：漏填就是漏填，交给 _numeric_slot_error 显式判退回
        params["times"] = data.get("times")
    elif item["type"] == "cadre":
        params["grade"] = str(data.get("award") or data.get("level") or "").strip()
        params["tier"] = params["grade"]
        # 不再默认"称职"：替学生填考核结论会让"漏填"变成"考核称职"
        params["appraisal"] = str(data.get("role") or "").strip()

    if data.get("role") and item.get("team"):
        params["role"] = str(data["role"]).strip()
    if data.get("rank") and item.get("share"):
        params["rank"] = str(data["rank"]).strip()

    # 计量型条目（按小时 / 按次 / 按档位）**不允许缺省槽位**。
    # 旧实现里 per_time 写的是 params["times"] = data.get("times") or 1：申报表没填次数时
    # 悄悄按 1 次算，于是"忘了填"和"确实 1 次"在审核结果里长得一模一样，
    # 老师无法发现漏填，学生也无从知道要补。这里改成显式报缺，判退回。
    slot_error = _numeric_slot_error(item["type"], params)
    if slot_error:
        result["reasons"].append(slot_error)
        result["detail"] = item.get("note", "")
        result["verdict"] = "reject"
        return result

    # 分值表型条目常常只覆盖部分级别（高质量学科竞赛只有国家级/省级/市厅级，
    # 没有校级）。这时若申报的是校级或院级，应改按"一般性学科竞赛"计分，
    # 而不是把整条判为退回——这是审核时最常见的口径切换。
    if item["type"] == "matrix":
        item_id, switched = _fallback_level_table(item_id, params.get("level"))
        if switched:
            item = sutuo_tool.ITEMS[item_id]
            result["item_id"] = item_id
            result["clause"] = item.get("clause", "")
            result["proof"] = item.get("proof", "")
            result["reasons"].append(
                f"申报级别「{params.get('level')}」不在「{switched['from']}」的分值档位内，"
                f"按「{switched['to']}」计分"
            )

    try:
        calc = sutuo_tool.calc_item(item_id, params)
    except ValueError as exc:
        result["reasons"].append(f"参数不完整：{exc}")
        result["detail"] = item.get("note", "")
        return result

    result["item_id"] = item_id
    result["credits"] = calc["credits"]
    result["detail"] = calc["detail"]
    result["module"] = calc["module"]

    # 同一条款在 2016 年版的口径：审核争议多出在两版交界，这里直接摆出旧分。
    # 旧办法没有团队系数，角色字段不参与匹配（strict=False）。
    legacy = diff_tool.score_for(item_id, params, strict=False)
    result["legacy_credits"] = (legacy or {}).get("old")

    if not data.get("evidence"):
        result["reasons"].append(f"缺证明材料：{calc.get('proof') or '需按学校要求提供佐证'}")

    if declared is not None:
        if abs(declared - calc["credits"]) > 1e-6:
            gap = declared - calc["credits"]
            if gap > 0:
                result["reasons"].append(
                    f"申报 {declared:g} 分高于按规则复算的 {calc['credits']:g} 分，多报 {gap:g} 分，以规则为准"
                )
            else:
                result["reasons"].append(
                    f"申报 {declared:g} 分低于规则应得 {calc['credits']:g} 分，建议按 {calc['credits']:g} 分认定"
                )

    if not result["reasons"]:
        result["verdict"] = "pass"
    elif any("缺证明材料" in r or "高于" in r or "参数不完整" in r or "无法对应" in r for r in result["reasons"]):
        result["verdict"] = "reject"
    else:
        result["verdict"] = "warn"

    # 兜底拦截：复算结果是 0 分（或负数）却给出"通过"，等于告诉学生这一条能加分——
    # 实际一分不加。规则引擎算出 0 分只有两种原因：该情形本来不计分，或参数落到了
    # 不计分档位。两种都必须由老师看一眼，所以降级为待核实并写清原因。
    if result["verdict"] == "pass" and (calc["credits"] or 0) <= 0:
        result["verdict"] = "warn"
        result["reasons"].append(
            "按规则复算为 0 分，请核实该情形的档位是否填对（0 分项不应按通过处理）"
        )
    return result


_VERDICT_LABEL = {"pass": "通过", "warn": "待核实", "reject": "退回"}


def _term_of(row: dict) -> str:
    """取学期（去重 key 的一部分；申报表没写学期时按空串处理，即"不区分学期"）。"""
    return str(row.get("term") or "").strip()


def check_batch(rows: list[dict], headers: list[str] | None = None) -> dict:
    """批量初审：返回逐条结果 + 汇总统计 + 重点问题清单。"""
    # 表头要把所有行的键合并：逐行录入时后面的行可能多出列（如时长、排名），
    # 只取第一行会导致这些列被当成无关字段丢掉。
    if headers:
        all_headers = list(headers)
    else:
        all_headers = []
        for row in rows:
            for key in row:
                if key not in all_headers:
                    all_headers.append(key)
    module_map = normalize_columns(all_headers) if rows else {}
    results = [check_row(r, module_map) for r in rows]

    counts = {"pass": 0, "warn": 0, "reject": 0}
    for r in results:
        counts[r["verdict"]] = counts.get(r["verdict"], 0) + 1

    # 同一学生同一项目重复申报：2026 版附件 1/2/3 第三条按最高等级计分、不重复累加。
    # 但按次/按小时计分的条目（志愿时长、主题活动、听报告）本来就允许累计，不算重复。
    seen: dict[tuple, dict] = {}
    duplicates = []
    for r in results:
        if not r["student_id"] or not r["item_id"]:
            continue
        item = sutuo_tool.ITEMS.get(r["item_id"]) or {}
        if item.get("type") in ("per_time", "per_hours") or item.get("repeatable"):
            continue
        # 去重 key 带上学期：同一学生同一项目在不同学期重复申报，本来就是要分开认定的
        # （"每年都参加"是常态）。旧 key 只有 (学号, 条目)，跨学期会被误判成重复申报并
        # 提示"按最高等级计分、不重复累加"，等于悄悄扣掉学生一整个学期的成果。
        key = (r["student_id"], r["item_id"], _term_of(r))
        if key in seen:
            duplicates.append({
                "student_id": r["student_id"],
                "name": r["name"],
                "item_id": r["item_id"],
                "item_text": r["item_text"],
                "term": _term_of(r),
                "note": "同一学生同一项目重复申报，按规定按最高等级计分、不重复累加",
                "clause": "附件1/2/3 第三条",
            })
        else:
            seen[key] = r

    total_declared = round(sum(r["declared"] for r in results if r["declared"]), 1)
    total_calc = round(sum(r["credits"] for r in results if r["credits"]), 1)

    return {
        "results": results,
        "counts": counts,
        "total": len(results),
        "duplicates": duplicates,
        "declared_sum": total_declared,
        "calc_sum": total_calc,
        "diff_sum": round(total_declared - total_calc, 1),
        # pass_rate 是 **0~1 比例**（不是百分数）：前端 formatRatio 会再乘 100。
        # 旧实现返回 33.3，前端按比例又乘了一次 100，界面上就成了 3330%。
        "pass_rate": round(counts["pass"] / len(results), 4) if results else 0.0,
    }


# ---------------- 班级概况 ----------------

def class_overview(students: list[dict], records_by_student: dict[str, list[dict]]) -> dict:
    """按学生汇总素拓与学业状态，给出预警分级。"""
    rows = []
    for s in students:
        sid = s["student_id"]
        records = records_by_student.get(sid, [])
        diag = sutuo_tool.diagnose(records, s.get("edu_type", "本科"))
        failed = int(s.get("failed_courses") or 0)
        gap = diag["total_gap"]
        # 预警阈值按"缺口占总要求的比例"判，而不是写死绝对分：
        # 本科素拓要求 4 分、专插本只要 1.5 分，同一个"差 1 分"对专插本已是 67% 的缺口，
        # 用绝对分判级会把专插本学生一律判成"关注"，把真正危险的漏掉。
        required = float(diag.get("total_required") or 0)
        ratio = (gap / required) if required > 0 else 0.0
        if gap <= 0 and failed == 0:
            level, label = "ok", "正常"
        elif ratio <= WATCH_GAP_RATIO and failed <= WATCH_FAILED_MAX:
            level, label = "watch", "关注"
        else:
            level, label = "risk", "预警"
        if failed >= RISK_FAILED_MIN or ratio >= RISK_GAP_RATIO:
            level, label = "risk", "重点预警"
        rows.append({
            "student_id": sid,
            "name": s.get("name", ""),
            "major": s.get("major", ""),
            "grade": s.get("grade", ""),
            "edu_type": s.get("edu_type", "本科"),
            "sutuo_earned": diag["total_earned"],
            "sutuo_required": diag["total_required"],
            "sutuo_gap": gap,
            "sutuo_gap_ratio": round(ratio, 4),
            "failed_courses": failed,
            "total_credits": round(float(s.get("total_credits") or 0), 1),
            "level": level,
            "label": label,
            "verdict": diag["verdict"],
        })

    rows.sort(key=lambda r: (-_SEVERITY.get({"ok": 0, "watch": 1, "risk": 2}.get(r["level"], 0), 0),
                             -r["sutuo_gap"], -r["failed_courses"]))
    counts = {"ok": 0, "watch": 0, "risk": 0}
    for r in rows:
        counts[r["level"]] = counts.get(r["level"], 0) + 1
    return {
        "rows": rows,
        "counts": counts,
        "total": len(rows),
        "avg_earned": round(sum(r["sutuo_earned"] for r in rows) / len(rows), 2) if rows else 0.0,
        "need_attention": [r for r in rows if r["level"] in ("watch", "risk")],
    }


# ---------------- 审批回复 ----------------

def reply_text(check: dict, student_name: str = "", reviewer: str = "") -> str:
    """把一条校验结果写成可以直接发给学生的中文回复。"""
    who = student_name or check.get("name") or "同学"
    item = check.get("item_text") or check.get("item_id") or "该项申报"
    head = f"{who}：\n\n你提交的「{item}」已审核完毕。"
    if check["verdict"] == "pass":
        body = (
            f"\n\n审核结论：**通过**。\n"
            f"认定学分：{check['credits']:g} 分（{check['detail']}）。\n"
            f"依据：《大学生素质拓展学分实施办法（2026 年修订）》{check.get('clause', '')}。\n\n"
            "材料齐全，已计入你的素质拓展学分。请登录系统确认，如有疑问可回复本消息。"
        )
    elif check["verdict"] == "warn":
        body = (
            f"\n\n审核结论：**需要补充核实**。\n"
            f"按规则应认定：{check['credits']:g} 分。\n"
            "需要你确认的问题：\n"
            + "\n".join(f"- {r}" for r in check["reasons"])
            + f"\n\n依据：《大学生素质拓展学分实施办法（2026 年修订）》{check.get('clause', '')}。"
            "\n\n请按以上提示补充或更正后重新提交，我们会尽快复核。"
        )
    else:
        body = (
            "\n\n审核结论：**暂不通过，需要补正后重新提交**。\n问题如下：\n"
            + "\n".join(f"- {r}" for r in check["reasons"])
            + f"\n\n依据：《大学生素质拓展学分实施办法（2026 年修订）》{check.get('clause', '')}。"
        )
        if check.get("proof"):
            body += f"\n应提供的证明材料：{check['proof']}"
        body += "\n\n补正后可随时重新提交，不影响你的申报资格。"
    tail = f"\n\n—— {reviewer}" if reviewer else ""
    return head + body + tail


def reply_batch(batch: dict, reviewer: str = "", only_failed: bool = True) -> list[dict]:
    items = []
    for r in batch["results"]:
        if only_failed and r["verdict"] == "pass":
            continue
        items.append({
            "student_id": r["student_id"],
            "name": r["name"],
            "item": r["item_text"],
            "verdict": _VERDICT_LABEL.get(r["verdict"], r["verdict"]),
            "text": reply_text(r, reviewer=reviewer),
        })
    return items


def verdict_label(verdict: str) -> str:
    return _VERDICT_LABEL.get(verdict, verdict)
