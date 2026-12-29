# -*- coding: utf-8 -*-
"""新旧制度对照工具（纯规则表，不依赖大模型）。

用途：素拓办法 2026 年修订后，同一份材料按旧办法与新办法能差多少分，
是学生最关心、也是老师审核最容易出错的地方。本模块把两版差异固化成
config/rules/sutuo_diff.json，按"变化条目（changes）"与"算例（scores）"
两类对外提供查询，回答里的数字全部来自这里，不交给模型自由发挥。
"""
from __future__ import annotations

import json
import re

from config.settings import RULES_DIR
from tools import sutuo_tool

_DIFF = json.loads((RULES_DIR / "sutuo_diff.json").read_text(encoding="utf-8"))
META: dict = _DIFF["meta"]
CHANGES: list[dict] = _DIFF["changes"]


def _derive_new(row: dict) -> dict:
    """"新办法分值"一律由规则引擎现算，不接受手工填写。

    这里曾出现过一个很难发现的事故：对照表里手填的"核心刊物第二作者 2.5 分"
    与规则表的 4÷2=2 分不一致，于是同一个回答里既说"2 学分"又说"比旧办法
    少 1.5 学分"。把 new 改成派生值以后，文档、对照表与算分工具不可能再打架。
    """
    item = dict(row)
    item.pop("new", None)
    item.pop("delta", None)
    policy = str(item.get("policy") or "")
    params = dict(item.get("params") or {})
    item_id = str(params.pop("item_id", ""))

    derived = None
    if policy != "beyond_rank_limit" and item_id in sutuo_tool.ITEMS:
        try:
            derived = sutuo_tool.calc_item(item_id, params)["credits"]
        except ValueError:
            derived = None
    item["new"] = derived

    old = item.get("old")
    if derived is not None and old is not None:
        item["delta"] = round(float(derived) - float(old), 2)
    else:
        item["delta"] = None
    return item


SCORES: list[dict] = [_derive_new(row) for row in _DIFF["scores"]]

MODULE_LABEL = {
    "general": "通用",
    "academic": "学术科技",
    "arts": "文化艺术",
    "practice": "社会实践",
    "both": "学术科技 / 文化艺术",
}

# 关键词命中优先级：先按"条目关键词"算分，再退回全文包含
_TOPIC_WEIGHT = 3
_KEYWORD_WEIGHT = 2
_TEXT_WEIGHT = 1


def _norm(text: str) -> str:
    return re.sub(r"[（）()\s，,。、；;：:？?！!]", "", str(text or ""))


def _bigrams(text: str) -> set[str]:
    """中文没有空格，用二元切片做模糊命中，比整串包含稳。"""
    t = _norm(text)
    if len(t) < 2:
        return {t} if t else set()
    return {t[i:i + 2] for i in range(len(t) - 1)}


def _overlap(query: str, text: str) -> float:
    """问句二元切片落在目标文本里的比例，0~1。"""
    qb = _bigrams(query)
    if not qb:
        return 0.0
    return len(qb & _bigrams(text)) / len(qb)


def _change_text(change: dict) -> str:
    parts = [
        change.get("topic", ""),
        change.get("old", ""),
        change.get("new", ""),
        " ".join(change.get("keywords", [])),
    ]
    return _norm(" ".join(parts))


def _score_change(change: dict, query: str) -> float:
    """给一条变化打分：关键词命中权重最高，模糊命中做补充。"""
    q = _norm(query)
    if not q:
        return 0.0
    head = " ".join([change.get("topic", ""), " ".join(change.get("keywords", []))])
    total = 0.0
    for word in change.get("keywords", []):
        w = _norm(word)
        if w and w in q:
            total += _KEYWORD_WEIGHT
    if q in _norm(head):
        total += _TOPIC_WEIGHT
    total += _overlap(query, head) * _TOPIC_WEIGHT
    total += _overlap(query, _change_text(change)) * _TEXT_WEIGHT
    return total


_ITEM_HIT = 0.5


def _score_item(item: dict, query: str) -> float:
    """算例打分：问句二元切片与情景描述的吻合比例。"""
    text = " ".join([
        item.get("scenario", ""),
        item.get("id", ""),
        item.get("basis", {}).get("old", ""),
    ])
    return _overlap(query, text)


# ---------------- 对外查询 ----------------

def meta() -> dict:
    """两版办法的标题、发文与废止关系。"""
    return dict(META)


def changes(keyword: str = "", module: str = "") -> list[dict]:
    """按关键词与模块筛选变化条目；无关键词时返回全部（按配置顺序）。"""
    rows = CHANGES
    if module:
        rows = [c for c in rows if c.get("module") in (module, "general", "both")]
    if not keyword:
        return [dict(c) for c in rows]
    scored = [(_score_change(c, keyword), c) for c in rows]
    hit = [(s, c) for s, c in scored if s > 0]
    hit.sort(key=lambda pair: pair[0], reverse=True)
    return [dict(c) for _, c in hit]


def scores(keyword: str = "") -> list[dict]:
    """按关键词筛选新旧算例；无关键词时返回全部。"""
    if not keyword:
        return [dict(s) for s in SCORES]
    scored = [(_score_item(s, keyword), s) for s in SCORES]
    hit = [(v, s) for v, s in scored if v >= _ITEM_HIT]
    hit.sort(key=lambda pair: pair[0], reverse=True)
    return [dict(s) for _, s in hit]


def explain(keyword: str) -> dict:
    """回答"某一项新旧有什么区别"：返回最匹配的一条 + 其他候选。"""
    ranked = changes(keyword)
    if not ranked:
        return {"found": False, "change": None, "candidates": []}
    return {
        "found": True,
        "change": ranked[0],
        "candidates": [{"topic": c["topic"], "id": c["id"]} for c in ranked[1:4]],
    }


def score_of(keyword: str) -> dict:
    """返回某条算例的新旧对照（含差额）。"""
    ranked = scores(keyword)
    if not ranked:
        return {"found": False, "score": None}
    return {"found": True, "score": ranked[0]}


def _same_value(left, right) -> bool:
    if isinstance(left, bool) or isinstance(right, bool):
        return bool(left) is bool(right)
    try:
        return abs(float(left) - float(right)) < 1e-9
    except (TypeError, ValueError):
        return str(left).strip() == str(right).strip()


def score_for(item_id: str, params: dict | None = None, strict: bool = True) -> dict | None:
    """按活动 id 与参数找同一情景的旧口径，供算分/审核回答顺带对照。

    strict=True（面向学生）：参数键集合必须完全一致。历史实现只比较双方都有的键，
    于是"核心成员"的算分会挂上"个人独立完成"的旧算例——数字没错，情景错。
    strict=False（面向老师审单）：场景参数全部命中即可，多出来的角色/材料字段忽略。
    旧办法没有团队系数，所以"负责人/核心成员"在旧口径下同分，这里放宽才查得到。
    """
    params = {k: v for k, v in (params or {}).items()
              if k != "item_id" and v not in (None, "")}
    for s in SCORES:
        p = {k: v for k, v in (s.get("params") or {}).items() if k != "item_id"}
        if (s.get("params") or {}).get("item_id") != item_id:
            continue
        if strict:
            if set(p) != set(params) or not all(_same_value(p[k], params[k]) for k in p):
                continue
        else:
            if not p or not all(k in params and _same_value(p[k], params[k]) for k in p):
                continue
        return dict(s)
    return None


def summary() -> dict:
    """概览：变化条数、算例条数，以及分数变化最大的几项。"""
    changed = [s for s in SCORES if s.get("delta") not in (None, 0)]
    raised = sorted([s for s in changed if (s.get("delta") or 0) > 0],
                    key=lambda s: s["delta"], reverse=True)
    lowered = sorted([s for s in changed if (s.get("delta") or 0) < 0],
                     key=lambda s: s["delta"])
    lost = [s for s in SCORES if s.get("new") is None]
    return {
        "old_title": META["old_title"],
        "new_title": META["new_title"],
        "supersede": META["supersede"],
        "transition": META.get("transition", ""),
        "change_count": len(CHANGES),
        "score_count": len(SCORES),
        "raised": raised[:3],
        "lowered": lowered[:3],
        "no_longer_recognized": lost,
        "topics": [c["topic"] for c in CHANGES],
    }


def modules() -> dict:
    """模块中文名，供前端渲染筛选项。"""
    return dict(MODULE_LABEL)
