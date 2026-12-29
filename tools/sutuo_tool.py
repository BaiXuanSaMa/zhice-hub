# -*- coding: utf-8 -*-
"""素拓学分计算工具（深度工具，纯规则引擎，不依赖大模型）。

设计要点：
1. 所有分值来自 config/rules/sutuo_rules.json（开源版附带合成示例）；
2. 前端只让用户选"级别 / 奖项 / 次数 / 角色"，学分一律由本模块计算，不接受手填；
3. 团队系数、作者 1/N 分摊、封顶与下限都在这里算，口径写在返回值里，便于学生核对。
"""
from __future__ import annotations

import json
import math
import re

from config.settings import RULES_DIR

_RULES = json.loads((RULES_DIR / "sutuo_rules.json").read_text(encoding="utf-8"))
ITEMS: dict[str, dict] = {i["id"]: i for i in _RULES["items"]}
MODULES: dict[str, dict] = _RULES["modules"]
TEAM = _RULES.get("team", {})
SHARE = _RULES.get("author_share", {})

MODULE_EMOJI = {"academic": "🔬", "arts": "🎨", "practice": "🤝"}

TEAM_ROLES = ["负责人", "核心成员", "一般成员"]


# ---------------- 内部小工具 ----------------

def _norm(text: str) -> str:
    """把"省（部）级"和"省级"这类写法归一化后比较。"""
    return re.sub(r"[（）()\s]", "", str(text or "")).replace("级", "")


def _match_key(table: dict, value: str) -> str | None:
    """在字典表的键里找最匹配的一项：先精确，再归一化，最后包含判断。"""
    if not value:
        return None
    if value in table:
        return value
    target = _norm(value)
    for key in table:
        if _norm(key) == target:
            return key
    for key in table:
        if target and (target in _norm(key) or _norm(key) in target):
            return key
    return None


def _num(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


# 口语里的"一等奖/第二名"要能落到 2026 版表里的"第一顺位奖/第1名"
_AWARD_ALIAS = {
    "一等奖": ["一等奖", "金奖", "第一名", "第1名", "冠军"],
    "特等奖": ["特等奖", "特等"],
    "二等奖": ["二等奖", "银奖", "第二名", "第2名", "亚军"],
    "三等奖": ["三等奖", "铜奖", "第三名", "第3名", "季军"],
    "第一顺位奖": ["一等奖", "金奖", "第一名", "第1名", "冠军"],
    "第二顺位奖": ["二等奖", "银奖", "第二名", "第2名", "亚军"],
    "第三顺位奖": ["三等奖", "铜奖", "第三名", "第3名", "季军"],
    "第四顺位奖": ["四等奖", "第四名", "第4名"],
    "第五顺位奖": ["五等奖", "第五名", "第5名"],
    "优秀奖": ["优秀奖", "第六顺位", "第七顺位", "第八顺位", "入围奖", "其他奖", "其它奖"],
}


def _norm_award(table: dict, award: str) -> str:
    """把口语奖项换成表里的键名。"""
    if not award:
        return ""
    if award in table:
        return award
    for key, aliases in _AWARD_ALIAS.items():
        if award in aliases:
            for real in table:
                if real == key:
                    return real
            # 表里用的是"第 N 名"这类名次键
            for real in table:
                if any(a in real or real in a for a in aliases):
                    return real
    return award


def _round(value: float, decimals: int = 1) -> float:
    return round(float(value) + 1e-9, decimals)


# ---------------------------------------------------------------- 分值表缺档切换
# 有些分值表只覆盖部分级别：高质量学科竞赛只有国家级/省级/市厅级（没有校级、院级），
# 文化艺术竞赛只有国家级/地理区级/省级/厅级（没有校级、院级）。
# 这时申报校级/院级不是"退回"，而是按覆盖该级别的相近条目计分。
#
# **这张表是全项目唯一口径**：学生端（sutuo_matcher.guess_calc）与教师端
# （teacher.review.check_row）都走 calc_item，两边不会再出现"学生按 A 表算、
# 老师按 B 表算"的分歧。要加新的切换关系，只在这里加一行。
MATRIX_FALLBACK: dict[str, str] = {
    "academic_discipline_high": "academic_discipline_general",
    "arts_competition": "arts_other_competition",
}


def matrix_levels(item_id: str) -> set[str]:
    """某分值表覆盖的级别集合（空集合表示不是分值表型条目）。"""
    item = ITEMS.get(item_id) or {}
    return set((item.get("matrix") or {}).keys())


def table_has_level(item_id: str, level: str) -> bool:
    """该分值表是否覆盖这个级别（按 _norm 归一后比较，容忍"省（部）级"/"省级"写法）。"""
    lv = str(level or "").strip()
    if not lv:
        return False
    target = _norm(lv)
    for key in matrix_levels(item_id):
        keyed = _norm(key)
        if keyed == target or (target and (target in keyed or keyed in target)):
            return True
    return False


def resolve_matrix_item(item_id: str, level: str) -> tuple[str, dict | None]:
    """申报级别不在本表里时，按共用口径切到覆盖该级别的相近条目。

    返回 (最终条目 id, 切换说明)；不需要切换时说明为 None。
    """
    if not matrix_levels(item_id):
        return item_id, None
    if table_has_level(item_id, level):
        return item_id, None
    alt = MATRIX_FALLBACK.get(item_id)
    if not alt or not table_has_level(alt, level):
        return item_id, None
    return alt, {
        "from": (ITEMS.get(item_id) or {}).get("name", item_id),
        "to": (ITEMS.get(alt) or {}).get("name", alt),
    }


def _apply_floor(credits: float, level: str, item: dict) -> tuple[float, str]:
    """校级及以上团队的保底分：不足 floor 按 floor 计。"""
    floor = _num(item.get("floor", TEAM.get("floor", 0)))
    if not floor or not item.get("team"):
        return credits, ""
    levels = item.get("floor_levels") or TEAM.get("floor_levels", [])
    if level and _match_key({lv: 0 for lv in levels}, level) and credits < floor:
        return floor, f"校级及以上团队保底 {floor:g} 分"
    return credits, ""


# ---------------- 规则查询 ----------------

def get_meta() -> dict:
    return {
        "title": _RULES["meta"]["title"],
        "version": _RULES["meta"].get("version", ""),
        "issued": _RULES["meta"].get("issued", ""),
        "source_url": _RULES["meta"].get("source_url", ""),
        "total": _RULES["total"],
        "modules": MODULES,
        "global_rules": _RULES["global_rules"],
        "level_order": _RULES["level_order"],
        "team": TEAM,
    }


def catalog(module: str | None = None) -> list[dict]:
    """给前端下拉框用的条目目录。"""
    out = []
    for item in _RULES["items"]:
        if module and item["module"] != module:
            continue
        out.append({
            "id": item["id"],
            "module": item["module"],
            "module_name": MODULES[item["module"]]["name"],
            "name": item["name"],
            "type": item["type"],
            "clause": item.get("clause", ""),
            "options": _options_of(item),
            "note": item.get("note", ""),
            "proof": item.get("proof", ""),
            "team": bool(item.get("team")),
            "share": bool(item.get("share")),
            "cap": item.get("cap"),
        })
    return out


def _appraisal_keys(item: dict) -> list[str]:
    """学生干部表的考核结果键（排除 label）。"""
    for group in item["tiers"].values():
        return [k for k in group if k != "label"]
    return []


def _options_of(item: dict) -> list[str]:
    """列出某条目可选的值，前端据此渲染下拉菜单。"""
    t = item["type"]
    if t == "matrix":
        return [f"{lv} / {aw}" for lv in item["matrix"] for aw in item["matrix"][lv]]
    if t in ("level", "rank", "option"):
        return list(item["table"].keys())
    if t == "tier":
        return [f"≥{x['min']}{item.get('unit', '')}" for x in item["tiers"]]
    if t == "cadre":
        return list(item["tiers"].keys())
    return []


def cadre_groups(item: dict) -> list[dict]:
    """学生干部职务清单，供前端分组展示。"""
    return [
        {"key": key, "label": val.get("label", key),
         "grades": [{"name": k, "credits": v} for k, v in val.items() if k != "label"]}
        for key, val in item["tiers"].items()
    ]


# ---------------- 核心：单项学分计算 ----------------

def calc_item(item_id: str, params: dict | None = None) -> dict:
    """按规则计算单条活动的学分。

    参数示例：
      academic_top_competition -> {"level": "省级", "award": "二等奖", "role": "核心成员"}
      academic_paper_core      -> {"rank": 2}
      practice_volunteer       -> {"hours": 12}
      practice_cadre           -> {"grade": "院级C", "appraisal": "优秀", "full_year": True}
    """
    item = ITEMS.get(item_id)
    if not item:
        raise ValueError(f"未知的素拓条目：{item_id}")
    params = params or {}
    t = item["type"]
    detail = ""
    level_seen = ""
    extras: list[str] = []
    switched_from: dict | None = None

    if t == "matrix":
        level = _match_key(item["matrix"], params.get("level", ""))
        if not level:
            # 本表没有这一档：按共用口径看是否要换表（校级/院级 -> 一般性/其他类竞赛）。
            # 学生端与教师端都走这里，因此"学生能算、老师说不认"的口径分裂不会再出现。
            alt_id, switch = resolve_matrix_item(item_id, params.get("level", ""))
            if switch:
                alt_item = ITEMS[alt_id]
                alt_level = _match_key(alt_item["matrix"], params.get("level", ""))
                if alt_level:
                    item_id, item, level = alt_id, alt_item, alt_level
                    switched_from = switch
        if not level:
            raise ValueError(f"「{item['name']}」需要选择级别，可选：{list(item['matrix'])}")
        award = _match_key(item["matrix"][level], _norm_award(item["matrix"][level], params.get("award", "")))
        if not award:
            raise ValueError(f"「{item['name']}」需要选择奖项，可选：{list(item['matrix'][level])}")
        credits = float(item["matrix"][level][award])
        detail = f"{level} · {award}"
        level_seen = level

    elif t in ("level", "rank", "option"):
        keys = list(item["table"])
        raw = params.get("option") or params.get("level")
        if raw is None and t == "rank":
            # 论文/著作/专利类：表里只有"第一作者"一档，排名由 params["rank"] 决定，
            # 因此只要给了数字排名就直接取唯一档位。
            if str(params.get("rank") or "").isdigit():
                raw = keys[0]
            elif len(keys) == 1:
                raw = keys[0]
        if raw is None:
            raw = params.get("rank")
        key = _match_key(item["table"], raw or "") or (keys[0] if len(keys) == 1 else None)
        if not key:
            raise ValueError(f"「{item['name']}」需要选择一项，可选：{keys}")
        credits = item["table"][key]
        detail = key
        level_seen = key
        if credits is None:
            raise ValueError(f"「{item['name']}」在「{key}」档缺少分值，请检查当前规则配置")
        times = _num(params.get("times", 0))
        if times > 1 and item.get("repeatable"):
            credits = credits * times
            detail = f"{key} × {times:g} 次"

    elif t == "tier":
        value = _num(params.get("hours", params.get("count", 0)))
        chosen = None
        for tier in item["tiers"]:
            if value >= tier["min"]:
                chosen = tier
        if not chosen:
            raise ValueError(f"「{item['name']}」未达到最低 {item['tiers'][0]['min']}{item.get('unit', '')}")
        credits = chosen["credits"]
        detail = chosen["label"]

    elif t == "per_time":
        times = _num(params.get("times", 1), 1.0)
        credits = times * item["credits_per_time"]
        detail = f"{times:g} 次 × {item['credits_per_time']:g}"

    elif t == "per_hours":
        hours = _num(params.get("hours", 0))
        units = math.floor(hours / item["hours_per_unit"])
        credits = units * item["credits_per_unit"]
        detail = f"{hours:g} 小时 ≈ {units} 个 {item['hours_per_unit']} 小时单位（不足部分不计）"

    elif t == "fixed":
        credits = item["credits"]
        detail = "固定分值"

    elif t == "cadre":
        # 职务可以写在 grade 也可以是 tier，两个都认
        grade = str(params.get("grade") or params.get("tier") or "")
        if grade and grade not in item["tiers"]:
            matched = None
            for key, val in item["tiers"].items():
                if _norm(grade) and (_norm(grade) in _norm(val.get("label", "")) or _norm(grade) == _norm(key)):
                    matched = key
                    break
            grade = matched or grade
        appraisal = params.get("appraisal", "")
        if not params.get("full_year", True):
            credits = float(item.get("incomplete_year", 0.0))
            detail = "任职未满一学年（原则上不予加分）"
        else:
            table = item["tiers"].get(grade) or {}
            if not table:
                raise ValueError(f"「{item['name']}」需要选择职务，示例 key：{list(item['tiers'])[:5]}")
            if appraisal in ("不称职", "不合格"):
                credits = 0.0
                detail = "考核不称职，不计分"
            else:
                allowed = [k for k in table if k != "label"]
                key = _match_key({k: v for k, v in table.items() if k != "label"}, appraisal)
                if not key:
                    raise ValueError(f"需要选择考核结果，可选：{allowed}")
                credits = float(table[key])
                detail = f"{table.get('label', grade)} · {key}"
    else:
        raise ValueError(f"规则类型未实现：{t}")

    # —— 团队系数 ——
    role = params.get("role") or params.get("team_role")
    if role and item.get("team"):
        ratio = TEAM.get(role)
        if ratio is None:
            raise ValueError(f"团队角色可选：{TEAM_ROLES}")
        base = credits
        credits = _round(base * float(ratio), int(TEAM.get("decimals", 1)))
        credits, floor_msg = _apply_floor(credits, level_seen, item)
        extras.append(f"{role} × {float(ratio):g} = {credits:g} 分（基准 {base:g} 分）")
        if floor_msg:
            extras.append(floor_msg)

    # —— 作者/发明人 1/N 分摊 ——
    rank = params.get("rank") or params.get("author_rank")
    if rank and item.get("share"):
        try:
            n = int(rank)
        except (TypeError, ValueError):
            raise ValueError("作者排名需填数字（1 表示第一作者）")
        max_rank = int(SHARE.get("max_rank", 6))
        if n < 1 or n > max_rank:
            raise ValueError(f"合作成果最多认定前 {max_rank} 名作者")
        floor_val = float(SHARE.get("floor", 0.2))
        base = credits
        credits = _round(base / n, int(SHARE.get("decimals", 1)))
        if credits < floor_val:
            credits = floor_val
        extras.append(f"排名第 {n} 位 = {base:g} ÷ {n} = {credits:g} 分")

    # —— 封顶 ——
    cap = item.get("cap")
    if cap is not None and credits > float(cap):
        extras.append(f"按上限封顶 {float(cap):g} 分（原 {credits:g} 分）")
        credits = float(cap)

    credits = _round(credits, 1)
    if extras:
        detail = f"{detail}；" + "；".join(extras) if detail else "；".join(extras)

    return {
        "item_id": item_id,
        "name": item["name"],
        "module": item["module"],
        "module_name": MODULES[item["module"]]["name"],
        "credits": float(credits),
        "detail": detail,
        "clause": item.get("clause", ""),
        "params": params,
        "note": item.get("note", ""),
        "proof": item.get("proof", ""),
        "switched_from": switched_from,
    }


# ---------------- 达标诊断 ----------------

def diagnose(records: list[dict], edu_type: str = "本科") -> dict:
    """按模块统计已获学分并给出是否达标（2026 版口径：只看总学分）。"""
    edu_type = edu_type if edu_type in _RULES["total"] else "本科"
    stats = {}
    for m, meta in MODULES.items():
        suggested = (meta.get("suggested") or {}).get(edu_type)
        stats[m] = {
            "module": m,
            "name": meta["name"],
            "earned": 0.0,
            "required": meta.get("required"),
            "suggested": suggested,
            "count": 0,
        }
    for r in records:
        m = r.get("module") or ITEMS.get(r.get("item_id"), {}).get("module")
        if m in stats:
            stats[m]["earned"] = _round(stats[m]["earned"] + _num(r.get("credits")), 2)
            stats[m]["count"] += 1

    modules = []
    for m, s in stats.items():
        gap = 0.0
        if s["suggested"]:
            gap = _round(max(0.0, float(s["suggested"]) - s["earned"]), 2)
        modules.append({**s, "gap": gap, "passed": gap <= 0})

    total_required = float(_RULES["total"][edu_type])
    total_earned = _round(sum(s["earned"] for s in stats.values()), 2)
    total_gap = _round(max(0.0, total_required - total_earned), 2)
    strict_ok = total_gap <= 0
    balanced = all(m["passed"] for m in modules)

    if strict_ok and balanced:
        verdict = "已达标（总学分已修满，三个模块分布正常）"
    elif strict_ok:
        verdict = "总学分已修满，但模块分布不均衡，建议补齐薄弱模块（示例规则的模块分布用于规划建议）"
    else:
        verdict = f"未达标，还差 {total_gap:g} 学分"

    return {
        "edu_type": edu_type,
        "total_required": total_required,
        "total_earned": total_earned,
        "total_gap": total_gap,
        "modules": modules,
        "strict_ok": strict_ok,
        "balanced": balanced,
        # cross_ok 曾经是 strict_ok 的复制品：同一个布尔值出现两次，调用方无从判断
        # 该信哪个，也无法区分"总学分达标但模块不均衡"。2026 版取消模块最低分后，
        # 它只剩一个有意义的口径：**总学分已达标、但模块分布不均衡**（该去做规划建议）。
        # 是否达标一律以 total_gap / strict_ok 为准，不要再拿 cross_ok 当达标判据。
        "cross_ok": strict_ok and not balanced,
        "verdict": verdict,
        "clause_refs": [
            "第十一条：素质拓展学分最迟于毕业前一个学期期末前修满，未修满无法毕业。",
            "附件1/2/3 第三条：同一作品参加多项比赛按最高等级计分，不重复累加。",
        ],
        "version": _RULES["meta"].get("version", ""),
    }


# ---------------- 修读计划建议 ----------------

_PLAN_TEMPLATES = {
    "academic": [
        ("academic_lecture_attendee", {"times": 1}),
        ("academic_cert_language", {"option": "CET-4 合格以上"}),
        ("academic_discipline_general", {"level": "校级", "award": "参加者"}),
    ],
    "arts": [
        ("arts_reading", {"option": "评定合格", "times": 1}),
        ("arts_fitness", {"option": "合格（60-75 分）"}),
        ("arts_other_competition", {"level": "校级", "award": "参加者"}),
    ],
    "practice": [
        ("practice_theme_activity", {"times": 1}),
        ("practice_volunteer", {"hours": 15}),
        ("practice_blood", {"option": "义务献血者"}),
    ],
}


def plan_remaining(records: list[dict], edu_type: str = "本科") -> dict:
    """针对每个模块的缺口，给出可执行的"再做什么、做几次"清单。"""
    diag = diagnose(records, edu_type)
    plan = []
    for m in diag["modules"]:
        if m["passed"] or not m["suggested"]:
            continue
        gap = m["gap"]
        picks = []
        for item_id, params in _PLAN_TEMPLATES.get(m["module"], []):
            try:
                one = calc_item(item_id, params)
            except ValueError:
                continue
            if one["credits"] <= 0:
                continue
            times = max(1, math.ceil(round(gap / one["credits"], 4)))
            picks.append({
                "item_id": item_id,
                "name": one["name"],
                "params": one["params"],
                "credits_each": one["credits"],
                "times": times,
                "subtotal": _round(one["credits"] * times, 2),
                "clause": one["clause"],
            })
        plan.append({
            "module": m["module"],
            "module_name": m["name"],
            "gap": gap,
            "options": picks,
        })
    return {
        "plan": plan,
        "note": "以上为规划参考路径，任选其一即可填平缺口；实际认定以校素拓中心公布的活动为准。",
    }


# ---------------- 条款解释（供 RAG 之外的精确引用） ----------------

def explain(keyword: str) -> list[dict]:
    """按关键词精确检索规则条款，返回原文，避免大模型转述失真。

    团队系数与作者排名不是"条目"，而是作用在所有条目上的折算规则，
    审核时最常被追问，所以单独作为两条命中结果返回。
    """
    kw = (keyword or "").strip()
    hits: list[dict] = []
    team_text = (
        "团队获奖按贡献度折算：负责人 "
        f"{_RULES['team']['负责人']:.0%}、核心成员（不超过 3 名）{_RULES['team']['核心成员']:.0%}、"
        f"一般成员 {_RULES['team']['一般成员']:.0%}，四舍五入到小数点后 {_RULES['team']['decimals']} 位；"
        f"校级及以上个人实得不低于 {_RULES['team']['floor']:g} 分。"
    )
    share_text = (
        f"论文、专利、著作按作者排名折算：第 N 位作者计 1/N，仅认定前 {_RULES['author_share']['max_rank']} 名，"
        f"折算后低于 {_RULES['author_share']['floor']:g} 分按 {_RULES['author_share']['floor']:g} 分计。"
    )
    if any(k in kw for k in ("团队", "系数", "排名", "贡献")) or not kw:
        hits.append({"clause": "附件1 表1 注 1", "text": team_text})
    if any(k in kw for k in ("论文", "作者", "专利", "1/N", "排名")) or not kw:
        hits.append({"clause": "附件1 表2 注 2", "text": share_text})

    for key, rule in _RULES["global_rules"].items():
        if not kw or kw in rule.get("text", "") or kw in key:
            hits.append({"clause": rule.get("clause", ""), "text": rule.get("text", "")})
    for item in _RULES["items"]:
        haystack = item["name"] + item.get("note", "")
        if kw and kw in haystack:
            hits.append({
                "clause": item.get("clause", ""),
                "text": f"{item['name']}：{item.get('note') or item.get('proof') or '按' + item.get('clause', '') + '计分'}",
            })
        if len(hits) >= 8:
            break
    return hits


# ---------------- 审核辅助：材料清单 ----------------

def material_checklist(item_id: str) -> dict:
    """给教师/学生干部审核用：某条活动需要哪些证明材料。"""
    item = ITEMS.get(item_id)
    if not item:
        raise ValueError(f"未知的素拓条目：{item_id}")
    return {
        "item_id": item_id,
        "name": item["name"],
        "clause": item.get("clause", ""),
        "proof": item.get("proof", "当前示例未列出材料条件"),
        "academic": (item.get("clause", "").startswith("附件1")
                     or item.get("module") == "academic"),
    }
