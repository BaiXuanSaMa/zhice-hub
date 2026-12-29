# -*- coding: utf-8 -*-
"""教师指导工作量计算引擎（素拓成果指导教师工作量）。

依据：《示例高校大学生素质拓展学分计划指导教师工作量计算办法（试行）》
（本仓库附带合成演示规则）。规则数据在 config/rules/teacher_workload.json，
表 1~表 10 逐行转录自官方页面；special_rules 对应第十二条（四）的社会实践重点团队与
校级学生组织指导（不在 T1~T10 内，见契约 CR-01）。

设计约束（必须保持）：
- 纯函数 + 本地 JSON/种子文件，不调用大模型、不读写数据库、不依赖 Agent/API；
- 演示只计算分值，金额相关说明来自规则配置；
- 确定性：同一输入永远得到同一结果，所有分值统一保留 2 位小数。

对外接口（契约 2.2 + CR-01 / CR-01R）：
    calc_project(payload) -> dict
    distribute(base_points, advisors) -> dict
    query_teacher(teacher_id, year, category=None, include_excluded=True) -> dict
    simulate(payload) -> dict
    rules() -> dict
    validate_project(project) -> list[str]
"""

from __future__ import annotations

import copy
import json
import math
import os
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RULES_FILE = ROOT / "config" / "rules" / "teacher_workload.json"
DEFAULT_PROJECTS_FILE = ROOT / "data" / "seeds" / "guidance_projects.json"
PROJECTS_ENV = "WORKLOAD_PROJECTS_JSON"

CATEGORY_IDS = ("high_breakthrough", "high_excellent", "general")
RESULT_STATUSES = ("pending", "awarded", "finished", "rejected")
EXCLUDED_REASONS = (
    "duplicate_work",
    "first_advisor_cap",
    "invalid_share",
    "not_awarded",
    "table_missing",
)

__all__ = [
    "calc_project",
    "distribute",
    "query_teacher",
    "simulate",
    "rules",
    "validate",
    "validate_project",
    "load_projects",
    "ROOT",
    "RULES_FILE",
]


# ---------------------------------------------------------------------------
# 规则加载
# ---------------------------------------------------------------------------
def _load_json(path: Path | str) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


_RULES: dict = _load_json(RULES_FILE)


def rules() -> dict:
    """返回规则配置深拷贝（meta / tables / special_rules / categories / rules / matching）。"""
    return copy.deepcopy(_RULES)


def _tables() -> dict:
    return _RULES.get("tables") or {}


def _categories() -> dict:
    return _RULES.get("categories") or {}


def _rules_config() -> dict:
    return _RULES.get("rules") or {}


def _matching() -> dict:
    return _RULES.get("matching") or {}


def _special_rules() -> dict:
    return _RULES.get("special_rules") or {}


def _table(table_id: str) -> dict:
    return _tables().get(table_id) or {}


def _table_caption(table_id: str) -> str:
    return str(_table(table_id).get("caption") or table_id)


def _table_clause(table_id: str) -> str:
    return str(_table(table_id).get("clause") or "")


def _table_rows(table_id: str) -> list[dict]:
    return list(_table(table_id).get("rows") or [])


def _table_levels(table_id: str) -> list[str]:
    return list(_table(table_id).get("levels") or [])


def _table_awards(table_id: str) -> list[str]:
    out: list[str] = []
    for row in _table_rows(table_id):
        award = row.get("award") or row.get("type")
        if award and award not in out:
            out.append(award)
    return out


# ---------------------------------------------------------------------------
# 通用小工具
# ---------------------------------------------------------------------------
def _str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _int_or_none(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            return None
    return None


def _round_half_up(value: Any, decimals: int = 2) -> float:
    factor = 10 ** decimals
    return math.floor(float(value) * factor + 0.5) / factor


def _fmt(value: Any) -> str:
    """分值展示：整数不带 .0，其余保留去尾的 2 位小数。"""
    if value is None:
        return "?"
    number = float(value)
    if number.is_integer():
        return str(int(number))
    return f"{number:.2f}".rstrip("0").rstrip(".")


def _ok(base: Any, table_id: str | None, clause: str, detail: str) -> dict:
    return {
        "ok": True,
        "base_points": float(base),
        "table_id": table_id,
        "clause": clause,
        "detail": detail,
        "error": None,
        "options": None,
    }


def _err(
    error: str,
    *,
    table_id: str | None = None,
    clause: str = "",
    detail: str = "",
    options: list[str] | None = None,
) -> dict:
    return {
        "ok": False,
        "base_points": None,
        "table_id": table_id,
        "clause": clause,
        "detail": detail or error,
        "error": error,
        "options": options,
    }


def _resolve_level(table_id: str, raw: Any) -> str | None:
    """把输入级别解析成该表的规范级别（先精确匹配，再查别名）。"""
    text = _str(raw)
    if text is None:
        return None
    levels = _table_levels(table_id)
    if text in levels:
        return text
    aliases = _matching().get("level_aliases") or {}
    for level in levels:
        if text in (aliases.get(level) or []):
            return level
    return None


def _resolve_award(table_id: str, raw: Any) -> str | None:
    """把输入奖项解析成该表的规范奖项（先精确匹配，再查别名）。"""
    text = _str(raw)
    if text is None:
        return None
    awards = _table_awards(table_id)
    if text in awards:
        return text
    aliases = _matching().get("award_aliases") or {}
    for award in awards:
        if text in (aliases.get(award) or []):
            return award
    return None


def _find_row(table_id: str, level: str | None, award: str | None) -> dict | None:
    for row in _table_rows(table_id):
        row_level = row.get("level")
        row_award = row.get("award") or row.get("type")
        if row_level == level and row_award == award:
            return row
    return None


def _find_row_by_type(table_id: str, type_name: str) -> dict | None:
    for row in _table_rows(table_id):
        if (row.get("type") or "") == type_name:
            return row
    return None


def _special_type_of(competition_type: Any) -> str | None:
    return (_matching().get("special_type_by_competition_type") or {}).get(_str(competition_type))


def _competition_type_of_special(special_type: Any) -> str | None:
    mapping = _matching().get("special_type_by_competition_type") or {}
    for ctype, stype in mapping.items():
        if stype == special_type:
            return ctype
    return None


def _effective_competition_type(payload: dict) -> str:
    ctype = _str(payload.get("competition_type"))
    if ctype:
        return ctype
    special_type = _str(payload.get("special_type"))
    if special_type:
        return _competition_type_of_special(special_type) or ""
    return ""


def _effective_category(payload: dict) -> str | None:
    category = _str(payload.get("category"))
    if category:
        return category
    special_type = _str(payload.get("special_type")) or _special_type_of(payload.get("competition_type"))
    if special_type:
        return "high_excellent"
    return None


def _status_requirement(competition_type: Any) -> str:
    req = _matching().get("status_requirements") or {}
    if _str(competition_type) in (req.get("finished") or []):
        return "finished"
    return "awarded"


def _status_ok(competition_type: Any, status: Any) -> bool:
    if status is None:
        return True
    text = _str(status)
    if text not in RESULT_STATUSES:
        return False
    return text == _status_requirement(competition_type)


def _category_hint_for_table(table_id: str) -> str | None:
    for category_id, cfg in _categories().items():
        if table_id in (cfg.get("tables") or []):
            return category_id
    return None


def _cap_applies_to() -> list[str]:
    return list(_rules_config().get("cap_applies_to") or [])


# ---------------------------------------------------------------------------
# 分值匹配（不校验 result_status，供 calc_project 与 query_teacher 共用）
# ---------------------------------------------------------------------------
def _calc_base(payload: dict) -> dict:
    payload = payload if isinstance(payload, dict) else {}
    category = _str(payload.get("category"))
    competition_type = _str(payload.get("competition_type"))
    special_type = _str(payload.get("special_type")) or _special_type_of(competition_type)

    if special_type is not None:
        return _calc_special_base(payload, category, competition_type, special_type)

    if category is None:
        return _err(
            "缺少 category（工作量类别：high_breakthrough / high_excellent / general）",
            options=list(_categories().keys()),
        )
    if category not in _categories():
        return _err(
            f"category={category!r} 非法，只能是 high_breakthrough / high_excellent / general",
            options=list(_categories().keys()),
        )
    if competition_type is None:
        options = list((_categories().get(category) or {}).get("competition_types") or [])
        return _err(
            f"category={category} 缺少 competition_type（如 top_competition / high_discipline）",
            options=options,
        )
    allowed_types = list((_categories().get(category) or {}).get("competition_types") or [])
    if competition_type not in allowed_types:
        hint_category = None
        for other_id, cfg in _categories().items():
            if competition_type in (cfg.get("competition_types") or []):
                hint_category = other_id
                break
        message = f"competition_type={competition_type} 不属于 category={category}"
        if hint_category:
            message += f"；该类型应使用 category={hint_category}"
            return _err(message, options=[f"category={hint_category}"])
        return _err(message, options=allowed_types)

    if competition_type == "top_competition":
        return _calc_top_competition(payload, category)
    if competition_type == "challenge_cup_special":
        return _calc_challenge_cup_special(payload)
    if competition_type == "high_discipline":
        return _calc_rank_award_table(payload, "T6")
    if competition_type == "general_discipline":
        return _calc_rank_award_table(payload, "T9")
    if competition_type == "arts_sports":
        return _calc_arts_sports(payload)
    if competition_type == "dachuang":
        return _calc_dachuang(payload)
    if competition_type == "school_dachuang":
        return _calc_school_dachuang(payload)
    return _err(f"暂不支持的 competition_type={competition_type!r}")


# 三大赛的 subcategory 关键词 -> 赛事标签（数据来自 rules.matching.subcategory_keywords）
_TOP_TAG_TABLES: dict[str, list[str]] = {
    "innovation": ["T1", "T3"],      # 中国国际大学生创新大赛（互联网+ / 小挑）
    "dachallenge": ["T2", "T4"],     # “挑战杯”课外学术科技作品竞赛（大挑）
}


def subcategory_tag(competition_type: str | None, subcategory: Any) -> str:
    """按 subcategory 里的关键词判定赛事标签（innovation / dachallenge）；认不出返回空串。"""
    text = _str(subcategory) or ""
    if not text:
        return ""
    keywords_map = ((_matching().get("subcategory_keywords") or {}).get(_str(competition_type) or "") or {})
    for tag, keywords in keywords_map.items():
        if any(str(kw) in text for kw in keywords or []):
            return str(tag)
    return ""


def _calc_top_competition(payload: dict, category: str) -> dict:
    level_raw = payload.get("level")
    award_raw = payload.get("award")
    type_tables = list((_matching().get("table_by_competition_type") or {}).get("top_competition") or [])
    allowed = [tid for tid in type_tables if tid in (list((_categories().get(category) or {}).get("tables") or []))]
    if not allowed:
        return _err(
            f"category={category} 没有可用的三大赛分值表",
            options=list((_categories().get(category) or {}).get("tables") or []),
        )

    # 先按 subcategory 收窄候选表，再做 (级别, 奖项) 匹配。
    # 旧实现是"先在全部候选表里匹配，配到多张再让用户补 subcategory"，后果是：
    # 用户已经说了"大挑"，系统仍可能拿互联网+的分值表去算（只要那张表恰好有同一档），
    # 表现为"换了赛事名称，分值却不变"。收窄之后，赛事与分值表一一对应，
    # 该赛事没有这一档就直接报"本次赛事该档不存在"，绝不跨表拿一张别的表来凑。
    tag = subcategory_tag("top_competition", payload.get("subcategory"))
    sub = _str(payload.get("subcategory")) or ""
    groups = _matching()["subcategory_keywords"]["top_competition"]
    if sum(any(word in sub for word in words) for words in groups.values()) > 1:
        return _err("赛事子类同时包含不同分值表的赛事，请核实后只填一种")
    candidates = allowed
    if tag:
        narrowed = [tid for tid in allowed if tid in (_TOP_TAG_TABLES.get(tag) or [])]
        if narrowed:
            candidates = narrowed
        else:
            return _err(
                f"subcategory={_str(payload.get('subcategory'))!r} 对应的赛事在 category={category} 下没有分值表",
                options=list((_categories().get(category) or {}).get("tables") or []),
            )

    matches: list[tuple[str, str, str, dict]] = []
    for table_id in candidates:
        level = _resolve_level(table_id, level_raw)
        award = _resolve_award(table_id, award_raw)
        if level is None or award is None:
            continue
        row = _find_row(table_id, level, award)
        if row is not None:
            matches.append((table_id, level, award, row))

    if not matches:
        # 是否落在别的类别：给出可执行的类别修正建议（如国赛铜奖/省赛奖项 → high_excellent）。
        # 已知赛事标签时只在该赛事的表里找——否则"大挑"的申报可能被建议去按"互联网+"
        # 的分值表算，建议本身就是错的。
        hint_pool = list(_TOP_TAG_TABLES.get(tag) or _tables().keys())
        for table_id in hint_pool:
            if table_id in allowed:
                continue
            if table_id not in _tables():
                continue
            level = _resolve_level(table_id, level_raw)
            award = _resolve_award(table_id, award_raw)
            if level is None or award is None:
                continue
            row = _find_row(table_id, level, award)
            if row is None:
                continue
            hint = _category_hint_for_table(table_id)
            if hint and hint != category:
                return _err(
                    f"该奖项不在 category={category} 的计算范围；它命中{_table_caption(table_id)}："
                    f"{level} {award} = {_fmt(row.get('points'))} 分，应使用 category={hint}",
                    options=[f"category={hint}"],
                )
        # 候选表里没有这一档：报"本次赛事该档不存在"，**不跨表兜底**。
        # 跨表兜底（去别的表里找同名档位）看起来"总能算出一个分"，实际是把
        # 另一项赛事的分数安到这项赛事头上，比报错危险得多。
        options: list[str] = []
        for table_id in candidates:
            for row in _table_rows(table_id):
                options.append(f"{row.get('level')} / {row.get('award')}（{table_id}）")
        scope_text = ('、'.join(_table_caption(t) for t in candidates))
        return _err(
            f"本次赛事该档不存在：{scope_text} 中没有 level={level_raw!r}、award={award_raw!r} 的组合",
            options=options[:20] or candidates,
        )

    if len(matches) > 1:
        # 收窄后仍多解，说明 subcategory 没给或给得含糊，请用户补上
        return _err(
            "同一 (级别, 奖项) 命中多张表，请补充 subcategory（中国国际大学生创新大赛/小挑 或 大挑）",
            options=[f"{m[0]} {_table_caption(m[0])}" for m in matches],
        )

    table_id, level, award, row = matches[0]
    points = row.get("points")
    detail = (
        f"{_table_caption(table_id)}：{level} {award} = {_fmt(points)} 分"
        f"（{_table_clause(table_id)}）"
    )
    return _ok(points, table_id, _table_clause(table_id), detail)


def _calc_challenge_cup_special(payload: dict) -> dict:
    table_id = "T5"
    level_raw = payload.get("level")
    if level_raw is None:
        level = "国家级"
    else:
        level = _resolve_level(table_id, level_raw)
        if level is None:
            return _err(
                "表5“挑战杯”专项赛只有国家级奖项（特等奖（金奖）/一等奖（银奖）/二等奖（铜奖）/三等奖）",
                table_id=table_id,
                clause=_table_clause(table_id),
                options=["国家级"],
            )
    award_raw = payload.get("award")
    award = _resolve_award(table_id, award_raw)
    if award is None:
        return _err(
            "表5 奖项应为 特等奖（金奖）/一等奖（银奖）/二等奖（铜奖）/三等奖",
            table_id=table_id,
            clause=_table_clause(table_id),
            options=_table_awards(table_id),
        )
    row = _find_row(table_id, level, award)
    if row is None:
        return _err(
            f"表5 中 {level} 没有 {award} 档",
            table_id=table_id,
            clause=_table_clause(table_id),
            options=_table_awards(table_id),
        )
    points = row.get("points")
    detail = f"{_table_caption(table_id)}：{level} {award} = {_fmt(points)} 分（{_table_clause(table_id)}）"
    return _ok(points, table_id, _table_clause(table_id), detail)


def _calc_rank_award_table(payload: dict, table_id: str) -> dict:
    """按“级别 + 顺位奖”计分的表（T6 高级别学科竞赛、T9 一般性学科竞赛）。"""
    level_raw = payload.get("level")
    level = _resolve_level(table_id, level_raw)
    if level is None:
        error = f"{_table_caption(table_id)}：获奖等级必须是 " + "、".join(_table_levels(table_id))
        return _err(
            error,
            table_id=table_id,
            clause=_table_clause(table_id),
            options=_table_levels(table_id),
        )
    award_raw = payload.get("award")
    award = _resolve_award(table_id, award_raw)
    if award is None:
        error = f"{_table_caption(table_id)}：奖项必须是 " + "、".join(_table_awards(table_id))
        if table_id == "T6":
            error += "（高级别学科竞赛按“第N顺位奖”填报，第一顺位奖=最高等次）"
        return _err(
            error,
            table_id=table_id,
            clause=_table_clause(table_id),
            options=_table_awards(table_id),
        )
    row = _find_row(table_id, level, award)
    if row is None:
        combos = [
            f"{level} / {r.get('award')}"
            for r in _table_rows(table_id)
            if r.get("level") == level
        ]
        return _err(
            f"{_table_caption(table_id)}：{level} 没有“{award}”档（原文该档为空，不臆造分值）",
            table_id=table_id,
            clause=_table_clause(table_id),
            options=combos,
        )
    points = row.get("points")
    detail = f"{_table_caption(table_id)}：{level} {award} = {_fmt(points)} 分（{_table_clause(table_id)}）"
    return _ok(points, table_id, _table_clause(table_id), detail)


def _calc_arts_sports(payload: dict) -> dict:
    table_id = "T7"
    level = _resolve_level(table_id, payload.get("level"))
    if level is None:
        return _err(
            f"{_table_caption(table_id)}：获奖等级必须是 " + "、".join(_table_levels(table_id)),
            table_id=table_id,
            clause=_table_clause(table_id),
            options=_table_levels(table_id),
        )
    rank_raw = payload.get("rank")
    rank = _int_or_none(rank_raw)
    if rank is None:
        award_raw = _str(payload.get("award"))
        if award_raw:
            match = re.match(r"^第\s*(\d+)\s*名$", award_raw)
            if match:
                rank = int(match.group(1))
    if rank is None:
        return _err(
            "表7 按获奖名次（第1名~第8名）计分，请提供 rank（或在 award 中写“第N名”）",
            table_id=table_id,
            clause=_table_clause(table_id),
            options=[f"rank={i}" for i in range(1, 9)],
        )
    if rank < 1 or rank > 8:
        return _err(
            f"rank={rank} 超出表7 范围（第1名~第8名）",
            table_id=table_id,
            clause=_table_clause(table_id),
            options=[f"rank={i}" for i in range(1, 9)],
        )
    award = f"第{rank}名"
    row = _find_row(table_id, level, award)
    if row is None:  # pragma: no cover - 表7 行完整，正常不会走到
        return _err(
            f"表7 中 {level} 没有 {award} 档",
            table_id=table_id,
            clause=_table_clause(table_id),
            options=_table_awards(table_id),
        )
    points = row.get("points")
    detail = f"{_table_caption(table_id)}：{level} {award} = {_fmt(points)} 分（{_table_clause(table_id)}）"
    return _ok(points, table_id, _table_clause(table_id), detail)


def _calc_dachuang(payload: dict) -> dict:
    table_id = "T8"
    subcategory = _str(payload.get("subcategory")) or ""
    level_raw = _str(payload.get("level"))
    type_name: str | None = None
    explicit_type = _str(payload.get("type"))
    description = subcategory + (level_raw or "")
    if re.search(r"(非|不是|不属于|并非)\s*重点", description):
        return _err("表8 请核实项目类型，普通项目请填写正式名称，勿用否定描述", table_id=table_id)
    if "国家级" in description and "省级" in description:
        return _err("表8 项目级别与子类冲突，请核实国家级或省级", table_id=table_id)
    if explicit_type and _find_row_by_type(table_id, explicit_type) is not None:
        type_name = explicit_type
    elif "攀登" in subcategory or (level_raw and "攀登" in level_raw):
        type_name = "攀登计划重点项目" if "重点" in description else "攀登计划项目"
    else:
        level = None
        if level_raw in ("国家级", "国家（际）级", "国赛"):
            level = "国家级"
        elif level_raw in ("省级", "省部级", "省赛"):
            level = "省级"
        if level is None:
            return _err(
                "表8 需要项目级别（国家级/省级）或“攀登计划”类型；请提供 level 或 subcategory",
                table_id=table_id,
                clause=_table_clause(table_id),
                options=["国家级", "省级", "攀登计划重点项目", "攀登计划项目"],
            )
        if "重点" in subcategory:
            type_name = "国家级大创计划项目重点领域" if level == "国家级" else "省级大创重点领域项目"
        else:
            type_name = "国家级大创计划项目" if level == "国家级" else "省级大创计划项目"
    row = _find_row_by_type(table_id, type_name)
    if row is None:  # pragma: no cover - 防御性分支
        return _err(
            f"表8 中没有类型“{type_name}”",
            table_id=table_id,
            clause=_table_clause(table_id),
            options=[r.get("type") for r in _table_rows(table_id)],
        )
    points = row.get("points")
    detail = f"{_table_caption(table_id)}：{type_name} 结题 = {_fmt(points)} 分（{_table_clause(table_id)}）"
    return _ok(points, table_id, _table_clause(table_id), detail)


def _calc_school_dachuang(payload: dict) -> dict:
    table_id = "T10"
    level_raw = _str(payload.get("level"))
    if level_raw is not None and level_raw not in ("校级", "校级大创计划项目", "学校级"):
        return _err(
            "表10 只计校级大创计划项目（level=校级）",
            table_id=table_id,
            clause=_table_clause(table_id),
            options=["校级"],
        )
    rows = _table_rows(table_id)
    if not rows:  # pragma: no cover - 防御性分支
        return _err("表10 规则数据缺失", table_id=table_id, clause=_table_clause(table_id))
    row = rows[0]
    points = row.get("points")
    detail = f"{_table_caption(table_id)}：{row.get('type')} 结题 = {_fmt(points)} 分（{_table_clause(table_id)}）"
    return _ok(points, table_id, _table_clause(table_id), detail)


def _calc_special_base(
    payload: dict,
    category: str | None,
    competition_type: str | None,
    special_type: str,
) -> dict:
    special = _special_rules()
    if special_type not in special:
        return _err(
            f"未知 special_type={special_type!r}（可选：social_practice_team / student_org）",
            options=list(special.keys()) or ["social_practice_team", "student_org"],
        )
    cfg = special[special_type]
    expected_ctype = _competition_type_of_special(special_type)
    if competition_type is not None and expected_ctype and competition_type != expected_ctype:
        return _err(
            f"special_type={special_type} 对应 competition_type={expected_ctype}，不是 {competition_type}",
            options=[f"competition_type={expected_ctype}"],
        )
    effective_ctype = competition_type or expected_ctype or ""
    if category is not None:
        if category not in _categories():
            return _err(
                f"category={category!r} 非法，只能是 high_breakthrough / high_excellent / general",
                options=list(_categories().keys()),
            )
        if effective_ctype not in (list((_categories().get(category) or {}).get("competition_types") or [])):
            hint = None
            for other_id, other_cfg in _categories().items():
                if effective_ctype in (other_cfg.get("competition_types") or []):
                    hint = other_id
                    break
            return _err(
                f"category={category} 不含 competition_type={effective_ctype}",
                options=[f"category={hint}"] if hint else None,
            )

    clause = str(cfg.get("clause") or "")
    if special_type == "student_org":
        years_raw = payload.get("service_years", 1)
        years = _int_or_none(years_raw)
        if years is None or years < 1:
            return _err(
                "service_years 必须是 ≥1 的整数（指导年数，默认 1）",
                clause=clause,
                options=["1", "2", "3"],
            )
        per_year = cfg.get("points_per_year")
        try:
            per_year = float(per_year)
        except (TypeError, ValueError):  # pragma: no cover - 防御性分支
            return _err("special_rules.student_org.points_per_year 缺失", clause=clause)
        base = per_year * years
        detail = (
            f"校级学生组织（社团、艺术团等）指导教师：{_fmt(per_year)} 分/年 × {years} 年 "
            f"= {_fmt(base)} 分（{clause}）"
        )
        return _ok(base, None, clause, detail)

    team_level = _str(payload.get("team_level")) or _str(payload.get("level"))
    points_map = cfg.get("points") or {}
    if team_level is None or team_level not in points_map:
        values = list(points_map.keys())
        return _err(
            "社会实践重点团队需要 team_level，可选：" + "、".join(values),
            clause=clause,
            options=values,
        )
    base = points_map[team_level]
    detail = (
        f"社会实践与志愿服务活动指导教师：{team_level} = {_fmt(base)} 分"
        f"（{clause}；同一团队同一年度只计最高等级）"
    )
    return _ok(base, None, clause, detail)


# ---------------------------------------------------------------------------
# 契约接口：calc_project
# ---------------------------------------------------------------------------
def calc_project(payload: dict) -> dict:
    """单个项目工作量计算。

    payload: {category, subcategory?, competition_type, level?, award?, ranking_mode?,
              rank?, result_status?, special_type?, team_level?, service_years?}
    -> {ok, base_points, table_id, clause, detail, error, options}
    """
    payload = payload if isinstance(payload, dict) else {}
    result = _calc_base(payload)
    if not result["ok"]:
        return result
    competition_type = _effective_competition_type(payload)
    status = payload.get("result_status")
    if status is not None and not _status_ok(competition_type, status):
        requirement = _status_requirement(competition_type)
        needed = "结题（finished）" if requirement == "finished" else "获奖/立项（awarded）"
        return _err(
            f"result_status={status!r} 不满足计分条件：该项目需为 {needed}；"
            f"pending/rejected 不计工作量（excluded_reason=not_awarded）",
            table_id=result["table_id"],
            clause=result["clause"],
            detail=result["detail"],
        )
    return result


# ---------------------------------------------------------------------------
# 契约接口：distribute
# ---------------------------------------------------------------------------
def _allocate_points(base_points: float, shares: list[float], decimals: int) -> list[float]:
    """按比例分配并把舍入误差补给余数最大者，保证各人合计 == 四舍五入后的基准分。"""
    factor = 10 ** decimals
    target = int(_round_half_up(base_points, decimals) * factor)
    raw = [float(base_points) * share * factor for share in shares]
    cents = [math.floor(x) for x in raw]
    diff = target - sum(cents)
    remainders = [raw[i] - cents[i] for i in range(len(raw))]
    order = sorted(range(len(raw)), key=lambda i: (-remainders[i], i))
    index = 0
    while diff > 0 and order:
        cents[order[index % len(order)]] += 1
        diff -= 1
        index += 1
    while diff < 0 and order:  # pragma: no cover - 理论上不会出现
        cents[order[-1 - (index % len(order))]] -= 1
        diff += 1
        index += 1
    return [round(c / factor, decimals) for c in cents]


def distribute(base_points: Any, advisors: list[dict]) -> dict:
    """把项目基准分值按指导教师分配比例拆到各人。

    advisors: [{teacher_id, order, share?}]；share 缺省只允许单教师（=1）。
    校验：合计 1（±0.0001）、按 order 非递增、第一指导教师达到配置的最小比例、order 从 1 连续。
    非法输入返回 ok=False + errors（不抛异常）。
    """
    errors: list[str] = []
    warnings: list[str] = []
    decimals = int(_rules_config().get("round_decimals") or 2)
    tolerance = float(_rules_config().get("share_sum_tolerance") or 0.0001)
    min_share = float(_rules_config().get("first_advisor_min_share") or 0.4)

    try:
        base = float(base_points)
    except (TypeError, ValueError):
        return {"ok": False, "rows": [], "errors": ["base_points 必须是数字"], "total": 0.0, "warnings": []}
    if isinstance(base_points, bool) or not math.isfinite(base) or base < 0:
        return {"ok": False, "rows": [], "errors": ["base_points 必须是 ≥0 的数字"], "total": 0.0, "warnings": []}

    if not isinstance(advisors, list) or not advisors:
        return {
            "ok": False,
            "rows": [],
            "errors": ["advisors 不能为空：至少要有第一指导教师（order=1）"],
            "total": 0.0,
            "warnings": [],
        }

    parsed: list[dict] = []
    for index, advisor in enumerate(advisors):
        if not isinstance(advisor, dict):
            errors.append(f"第 {index + 1} 位指导教师必须是对象（{{teacher_id, order, share}}）")
            continue
        teacher_id = _str(advisor.get("teacher_id"))
        if not teacher_id:
            errors.append(f"第 {index + 1} 位指导教师缺少 teacher_id")
        order = _int_or_none(advisor.get("order"))
        if order is None or order < 1:
            errors.append(f"教师 {teacher_id or index + 1} 的 order 必须是 ≥1 的整数（1=第一指导教师）")
        share_raw = advisor.get("share")
        share: float | None = None
        if share_raw is not None:
            try:
                share = float(share_raw)
            except (TypeError, ValueError):
                errors.append(f"教师 {teacher_id or index + 1} 的 share 必须是数字")
                share = None
            else:
                if isinstance(share_raw, bool) or not math.isfinite(share) or share < 0:
                    errors.append(f"教师 {teacher_id or index + 1} 的 share 必须是 0~1 的数字")
                    share = None
        parsed.append({"teacher_id": teacher_id, "order": order, "share": share})

    if errors:
        return {"ok": False, "rows": [], "errors": errors, "total": 0.0, "warnings": []}

    teacher_ids = [item["teacher_id"] for item in parsed]
    if len(set(teacher_ids)) != len(teacher_ids):
        return {
            "ok": False,
            "rows": [],
            "errors": ["同一项目内指导教师重复，不能重复分配"],
            "total": 0.0,
            "warnings": [],
        }
    orders = sorted(item["order"] for item in parsed)
    if orders != list(range(1, len(parsed) + 1)):
        return {
            "ok": False,
            "rows": [],
            "errors": [
                "指导顺序必须从 1 开始连续编号且不重复（当前："
                + "、".join(str(item["order"]) for item in parsed)
                + "）"
            ],
            "total": 0.0,
            "warnings": [],
        }

    ordered = sorted(parsed, key=lambda item: item["order"])
    if len(ordered) == 1:
        share = ordered[0]["share"]
        if share is None:
            share = 1.0
        if abs(share - 1.0) > tolerance:
            return {
                "ok": False,
                "rows": [],
                "errors": [f"只有一位指导教师时 share 必须为 1（当前 {share}）"],
                "total": 0.0,
                "warnings": [],
            }
        ordered[0]["share"] = 1.0
    else:
        missing = [item["teacher_id"] for item in ordered if item["share"] is None]
        if missing:
            return {
                "ok": False,
                "rows": [],
                "errors": ["多位指导教师必须提供分配比例 share：" + "、".join(missing)],
                "total": 0.0,
                "warnings": [],
            }
        total_share = sum(item["share"] for item in ordered)
        if abs(total_share - 1.0) > tolerance:
            return {
                "ok": False,
                "rows": [],
                "errors": [f"分配比例合计必须为 1（当前 {total_share:.4f}，合计 {total_share:.2%}）"],
                "total": 0.0,
                "warnings": [],
            }
        if any(item["share"] <= 0 for item in ordered):
            return {"ok": False, "rows": [], "errors": ["分配比例必须大于 0"], "total": 0.0, "warnings": []}
        for left, right in zip(ordered, ordered[1:]):
            if left["share"] < right["share"] - 1e-9:
                return {
                    "ok": False,
                    "rows": [],
                    "errors": [
                        f"分配比例必须按指导顺序非递增：order={left['order']} 的 {left['share']:.4f} "
                        f"小于 order={right['order']} 的 {right['share']:.4f}"
                    ],
                    "total": 0.0,
                    "warnings": [],
                }
        if ordered[0]["share"] < min_share - 1e-9:
            return {
                "ok": False,
                "rows": [],
                "errors": [
                    f"第一指导教师（order=1）占比不得小于 {min_share:.0%}，当前为 {ordered[0]['share']:.2%}"
                ],
                "total": 0.0,
                "warnings": [],
            }

    shares = [float(item["share"]) for item in ordered]
    points_list = _allocate_points(base, shares, decimals)
    rows = [
        {
            "teacher_id": item["teacher_id"],
            "order": int(item["order"]),
            "share": round(float(item["share"]), 4),
            "points": points_list[index],
        }
        for index, item in enumerate(ordered)
    ]
    total = round(sum(points_list), decimals)
    return {"ok": True, "rows": rows, "errors": [], "total": total, "warnings": warnings}


# ---------------------------------------------------------------------------
# 查询：年度汇总
# ---------------------------------------------------------------------------
def _project_sort_key(project: dict) -> tuple:
    project_id = project.get("project_id", project.get("id"))
    numeric = _int_or_none(project_id)
    if numeric is not None:
        return (0, numeric)
    return (1, str(project_id if project_id is not None else ""))


def _project_work_key(project: dict) -> str:
    work_key = _str(project.get("work_key"))
    if work_key:
        return work_key
    competition_type = _effective_competition_type(project)
    special_type = _str(project.get("special_type")) or _special_type_of(competition_type)
    title = _str(project.get("title")) or ""
    year = _int_or_none(project.get("year"))
    if special_type:
        return f"auto:{special_type}:{title}:{year}"
    return f"auto:{competition_type}:{title}:{year}"


def _query_limits() -> dict:
    cfg = _rules_config()
    return {
        "first_advisor_min_share": cfg.get("first_advisor_min_share"),
        "first_advisor_max_projects_per_type": cfg.get("first_advisor_max_projects_per_type"),
        "cap_applies_to": _cap_applies_to(),
        "same_work_same_year_highest_only": cfg.get("same_work_same_year_highest_only"),
        "round_decimals": cfg.get("round_decimals"),
        "point_value_cny": cfg.get("point_value_cny"),
        "high_quality_cap_ratio": cfg.get("high_quality_cap_ratio"),
        "high_quality_cap_note": cfg.get("high_quality_cap_note"),
    }


def _build_workload_record(project: dict, advisor: dict, sequence: int) -> dict:
    """构造一条内部明细（下划线字段用于去重/上限排序，输出前会剥离）。"""
    competition_type = _effective_competition_type(project)
    category = _effective_category(project)
    special_type = _str(project.get("special_type")) or _special_type_of(competition_type)
    team_level = (_str(project.get("team_level")) or _str(project.get("level"))) if special_type == "social_practice_team" else None
    service_years = None
    if special_type == "student_org":
        service_years = _int_or_none(project.get("service_years", 1))
        service_years = 1 if service_years is None else service_years

    base_result = _calc_base(project)
    base_points = base_result.get("base_points") if base_result.get("ok") else None

    distribution = distribute(base_points, project.get("advisors") or []) if base_points is not None else None
    share = None
    points = None
    if distribution is not None and distribution.get("ok"):
        for row in distribution["rows"]:
            if row["teacher_id"] == _str(advisor.get("teacher_id")):
                share = row["share"]
                points = row["points"]
                break
    if share is None:
        raw_share = advisor.get("share")
        if isinstance(raw_share, (int, float)) and not isinstance(raw_share, bool):
            share = round(float(raw_share), 4)

    status = project.get("result_status")
    excluded_reason: str | None = None
    if status is not None and not _status_ok(competition_type, status):
        excluded_reason = "not_awarded"
    elif not base_result.get("ok"):
        excluded_reason = "table_missing"
    elif distribution is not None and not distribution.get("ok"):
        excluded_reason = "invalid_share"

    return {
        "project_id": project.get("project_id", project.get("id")),
        "title": _str(project.get("title")) or "",
        "category": category,
        "subcategory": _str(project.get("subcategory")),
        "competition_type": competition_type or None,
        "level": _str(project.get("level")),
        "award": _str(project.get("award")),
        "base_points": base_points,
        "share": share,
        "points": points,
        "eligible": excluded_reason is None,
        "excluded_reason": excluded_reason,
        "table_id": base_result.get("table_id"),
        "clause": base_result.get("clause") or "",
        "special_type": special_type,
        "team_level": team_level,
        "service_years": service_years,
        "_work_key": _project_work_key(project),
        "_year": _int_or_none(project.get("year")),
        "_advisor_order": _int_or_none(advisor.get("order")),
        "_sequence": sequence,
    }


def level_priority(value: str | None) -> int | None:
    """越小级别越高。按同一规范比较别名，未知级别不能用于晋级。"""
    level = (_str(value) or "").removesuffix("重点团队")
    for canonical, aliases in _matching()["level_aliases"].items():
        if level in aliases:
            level = canonical
            break
    order = _RULES["level_order"]
    return order.index(level) if level in order else None


def _apply_same_work_dedupe(records: list[dict]) -> None:
    """同一作品同一年同一 competition_type 只计最高级别奖励（不累加）。"""
    groups: dict[tuple, list[dict]] = {}
    for record in records:
        if not record["eligible"]:
            continue
        key = (record["_work_key"], record["_year"], record["competition_type"])
        groups.setdefault(key, []).append(record)
    for group in groups.values():
        if len(group) < 2:
            continue
        def priority(item):
            rank = level_priority(item["team_level"] or item["level"])
            return (rank is None, rank, -item["base_points"], item["_sequence"])

        ordered = sorted(group, key=priority)
        for extra in ordered[1:]:
            extra["eligible"] = False
            extra["excluded_reason"] = "duplicate_work"


def _apply_first_advisor_cap(records: list[dict]) -> None:
    """同一年度同一竞赛类型，第一指导教师最多计 4 项（CR-01R：仅竞赛类）。"""
    cap = _int_or_none(_rules_config().get("first_advisor_max_projects_per_type")) or 4
    cap_types = _cap_applies_to()
    if not cap_types:
        return
    groups: dict[tuple, list[dict]] = {}
    for record in records:
        if not record["eligible"]:
            continue
        if record["_advisor_order"] != 1:
            continue
        if record["competition_type"] not in cap_types:
            continue
        key = (record["_year"], record["competition_type"])
        groups.setdefault(key, []).append(record)
    for group in groups.values():
        if len(group) <= cap:
            continue
        ordered = sorted(
            group,
            key=lambda item: (
                -(item["base_points"] if item["base_points"] is not None else -1),
                item["_sequence"],
            ),
        )
        for extra in ordered[cap:]:
            extra["eligible"] = False
            extra["excluded_reason"] = "first_advisor_cap"


def _public_record(record: dict) -> dict:
    return {
        "project_id": record["project_id"],
        "title": record["title"],
        "category": record["category"],
        "subcategory": record["subcategory"],
        "competition_type": record["competition_type"],
        "level": record["level"],
        "award": record["award"],
        "base_points": record["base_points"],
        "share": record["share"],
        "points": record["points"],
        "eligible": record["eligible"],
        "excluded_reason": record["excluded_reason"],
        "table_id": record["table_id"],
        "clause": record["clause"],
        "special_type": record["special_type"],
        "team_level": record["team_level"],
        "service_years": record["service_years"],
    }


def demo_projects_enabled() -> bool:
    from api import config

    return not config.is_production() and config.seed_demo_data()


def _query_projects(teacher_id: str, year: int) -> list[dict]:
    """正式统计只接收业务审核流程写入的记录。空结果及错误均不得触发示例回退。"""
    if demo_projects_enabled():
        return _seed_projects()
    from data_access.repository import list_guidance_projects

    records = list_guidance_projects(year=year, teacher_id=teacher_id)
    return [r for r in records if r.get("source") == "approved"]


def query_teacher(
    teacher_id: str,
    year: int,
    category: str | None = None,
    include_excluded: bool = True,
    *,
    projects: list[dict] | None = None,
) -> dict:
    """教师年度工作量汇总。

    生产读取审核成果。开发示例读取 data/seeds/guidance_projects.json（可用环境变量
    WORKLOAD_PROJECTS_JSON 或关键字参数 projects 换成数据库行/测试夹具）。
    total 只合计 eligible=True 的行；被剔除行保留在 rows 里供老师核对。
    """
    teacher_key = _str(teacher_id) or ""
    year_value = _int_or_none(year)
    limits = _query_limits()
    empty = {
        "teacher_id": teacher_key,
        "year": year_value,
        "total": 0.0,
        "high_quality_total": 0.0,
        "general_total": 0.0,
        "counts": {"projects": 0, "counted": 0, "excluded": 0},
        "rows": [],
        "limits": limits,
    }
    if not teacher_key or year_value is None:
        return empty
    if category is not None and category not in _categories():
        return empty

    if projects is None:
        projects = _query_projects(teacher_key, year_value)
    project_list = list(projects)
    project_list = [item for item in project_list if isinstance(item, dict)]
    project_list.sort(key=_project_sort_key)

    records: list[dict] = []
    for sequence, project in enumerate(project_list):
        if _int_or_none(project.get("year")) != year_value:
            continue
        advisors = project.get("advisors")
        if not isinstance(advisors, list):
            continue
        advisor = None
        for candidate in advisors:
            if isinstance(candidate, dict) and _str(candidate.get("teacher_id")) == teacher_key:
                advisor = candidate
                break
        if advisor is None:
            continue
        records.append(_build_workload_record(project, advisor, sequence))

    _apply_same_work_dedupe(records)
    _apply_first_advisor_cap(records)

    selected = [item for item in records if category is None or item["category"] == category]
    total = round(sum(item["points"] or 0 for item in selected if item["eligible"]), 2)
    high_quality_total = round(
        sum(
            item["points"] or 0
            for item in selected
            if item["eligible"] and item["category"] in ("high_breakthrough", "high_excellent")
        ),
        2,
    )
    general_total = round(
        sum(
            item["points"] or 0
            for item in selected
            if item["eligible"] and item["category"] == "general"
        ),
        2,
    )
    counted = sum(1 for item in selected if item["eligible"])
    rows = [_public_record(item) for item in selected if include_excluded or item["eligible"]]

    return {
        "teacher_id": teacher_key,
        "year": year_value,
        "total": total,
        "high_quality_total": high_quality_total,
        "general_total": general_total,
        "counts": {"projects": len(selected), "counted": counted, "excluded": len(selected) - counted},
        "rows": rows,
        "limits": limits,
    }


# ---------------------------------------------------------------------------
# 模拟
# ---------------------------------------------------------------------------
def simulate(payload: dict) -> dict:
    """分配模拟：{base_points, advisors} 或 {project, advisors}。"""
    payload = payload if isinstance(payload, dict) else {}
    warnings: list[str] = []
    project = payload.get("project")
    if isinstance(project, dict):
        base = calc_project(project)
        base_points = base.get("base_points") if base.get("ok") else None
        if not base.get("ok"):
            warnings.append("基准分值计算失败：" + str(base.get("error") or "未知原因"))
    else:
        base_points = payload.get("base_points")
        if isinstance(base_points, bool) or not isinstance(base_points, (int, float)) or base_points < 0:
            base = _err("需要 base_points（数字）或 project（项目对象）")
            base_points = None
            warnings.append("缺少 base_points 或 project，无法计算基准分值")
        else:
            base = _ok(float(base_points), None, "", "手工输入的基准分值（未经过规则表匹配）")

    advisors = payload.get("advisors") or []
    if base_points is None:
        distribution = {
            "ok": False,
            "rows": [],
            "errors": ["基准分值缺失，无法分配"],
            "total": 0.0,
            "warnings": [],
        }
    else:
        distribution = distribute(base_points, advisors)

    total_by_teacher = {row["teacher_id"]: row["points"] for row in (distribution.get("rows") or [])}

    category = _effective_category(project) if isinstance(project, dict) else None
    if base.get("ok") and category in ("high_breakthrough", "high_excellent"):
        settings = _rules_config()
        warnings.extend(str(settings[key]) for key in ("point_value_note", "high_quality_cap_note") if settings.get(key))
    if isinstance(project, dict):
        warnings.append(
            "同一年度同一竞赛类型第一指导教师最多计 4 项、同一作品同一年只计最高级别，"
            "需在年度汇总（query_teacher）时统一校验。"
        )
    return {
        "base": base,
        "distribution": distribution,
        "total_by_teacher": total_by_teacher,
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# 校验
# ---------------------------------------------------------------------------
def validate_project(project: dict) -> list[str]:
    """校验项目记录：字段、类别/类型一致性、教师分配比例。返回错误列表（空 = 通过）。"""
    if not isinstance(project, dict):
        return ["项目必须是 dict/对象"]

    errors: list[str] = []
    competition_type = _effective_competition_type(project)
    special_type = _str(project.get("special_type")) or _special_type_of(competition_type)
    category = _str(project.get("category"))
    if category is None and special_type:
        category = "high_excellent"
    elif category is None and _str(project.get("competition_type")) == "social_practice":
        category = "high_excellent"

    if category is None:
        errors.append("缺少 category（high_breakthrough / high_excellent / general）")
    elif category not in _categories():
        errors.append(f"category 非法：{category}")
    if not competition_type:
        errors.append(
            "缺少 competition_type（或 special_type），可用：" + "、".join(_RULES.get("competition_types") or {})
        )
    elif category in _categories() and competition_type not in (
        _categories()[category].get("competition_types") or []
    ):
        errors.append(f"competition_type={competition_type} 不属于 category={category}")

    if _int_or_none(project.get("year")) is None:
        errors.append("year 必须是整数年份")
    if not _str(project.get("title")):
        errors.append("缺少项目标题 title")
    if not _str(project.get("work_key")) and not special_type:
        errors.append("缺少 work_key（同一作品只计最高依赖它）")

    status = _str(project.get("result_status"))
    if status is not None and status not in RESULT_STATUSES:
        errors.append(f"result_status 非法：{status}（只能是 " + " / ".join(RESULT_STATUSES) + "）")

    base_result = _calc_base(project)
    if not base_result.get("ok"):
        errors.append(str(base_result.get("error") or "项目参数无法匹配分值表"))

    advisors = project.get("advisors")
    if not isinstance(advisors, list) or not advisors:
        errors.append("缺少指导教师 advisors（至少第一指导教师）")
    else:
        base = base_result.get("base_points") or 0.0
        distribution = distribute(base, advisors)
        errors.extend(distribution.get("errors") or [])
    return errors


def validate(project: dict) -> list[str]:
    """validate_project 的别名（任务板用 validate 指代）。"""
    return validate_project(project)


# ---------------------------------------------------------------------------
# 种子数据加载
# ---------------------------------------------------------------------------
_SEED_CACHE: dict[str, Any] = {"path": None, "mtime": None, "projects": []}


def load_projects(path: Any = None) -> list[dict]:
    """读取项目种子文件；path 缺省用环境变量 WORKLOAD_PROJECTS_JSON 或默认种子。"""
    target = Path(path) if path else Path(os.environ.get(PROJECTS_ENV) or DEFAULT_PROJECTS_FILE)
    try:
        data = _load_json(target)
    except (OSError, json.JSONDecodeError):
        return []
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if isinstance(data, dict):
        projects = data.get("projects") or []
        if isinstance(projects, list):
            return [item for item in projects if isinstance(item, dict)]
    return []


def _seed_projects() -> list[dict]:
    target = Path(os.environ.get(PROJECTS_ENV) or DEFAULT_PROJECTS_FILE)
    try:
        mtime = target.stat().st_mtime
    except OSError:
        return []
    if _SEED_CACHE["path"] == str(target) and _SEED_CACHE["mtime"] == mtime:
        return copy.deepcopy(_SEED_CACHE["projects"])
    projects = load_projects(target)
    _SEED_CACHE.update({"path": str(target), "mtime": mtime, "projects": projects})
    return copy.deepcopy(projects)
