# -*- coding: utf-8 -*-
"""办事流程引导工具（中度工具）。

数据来源：data/seeds/processes.json（学校公开办事指南整理版）。
用 BM25 在"事项名 + 关键词 + 办理部门"上做匹配，返回结构化的
办理步骤、材料清单、办理地点与温馨提示，而不是让模型自由发挥。

命中判定（本轮修正）：改成**绝对阈值**，不再"分数 > 0 就是命中"。
旧实现下"宿舍漏水怎么办"会命中"学生证补办"（中文单字二元切分会把
"怎/么/办"这类高频字切出微弱分数），用户拿到的是一份张冠李戴的流程。
现在必须同时满足：归一化覆盖率 >= MIN_QUERY_COVERAGE 且 BM25 原始分 >= MIN_BM25_SCORE，
不达标时 found=False、process=None，并把流程目录交给用户自己挑。
"""
from __future__ import annotations

import json
from functools import lru_cache

from config.settings import SEEDS_DIR
from rag.bm25 import BM25

PROCESS_FILE = SEEDS_DIR / "processes.json"

# 命中阈值：两个条件必须同时满足
MIN_QUERY_COVERAGE = 0.30   # BM25 得分 / 问句长度
MIN_BM25_SCORE = 3.0        # BM25 原始得分下限（挡住"个别高频字碰巧命中"）


def _coverage(query: str, best: float) -> float:
    """BM25 得分按问句长度归一，得到可解释的"这条问句有多少被命中"。

    BM25 分数随问句变长而累加，直接拿绝对分做阈值对长问句不公平；
    除以问句长度得到一个近似比例，配合 MIN_BM25_SCORE 双重把关。
    """
    length = len(query or "")
    if length <= 0:
        return 0.0
    return best / length


@lru_cache(maxsize=1)
def _load() -> tuple[list[dict], BM25]:
    raw = json.loads(PROCESS_FILE.read_text(encoding="utf-8"))
    procs = raw.get("processes", [])
    for p in procs:
        p["_search_text"] = " ".join(
            [p.get("name", ""), " ".join(p.get("keywords", [])), p.get("department", "")]
        )
    index = BM25([p["_search_text"] for p in procs])
    return procs, index


def list_all() -> list[dict]:
    """列出全部可办理事项，供前端"流程目录"使用。"""
    procs, _ = _load()
    return [{"id": p["id"], "name": p["name"], "department": p["department"]} for p in procs]


def guide(query: str, top_n: int = 1) -> dict:
    """按自然语言查询办事流程。"""
    query = (query or "").strip()
    procs, index = _load()
    if not procs:
        return {"found": False, "process": None, "alternatives": [], "catalog": [],
                "reason": "流程库为空"}

    scores = index.scores(query)
    best = max(scores) if scores else 0.0
    coverage = _coverage(query, best)
    if best < MIN_BM25_SCORE or coverage < MIN_QUERY_COVERAGE:
        # 不达标：明确说"没匹配上"，并把流程目录一并返回，让用户直接挑一个
        return {
            "found": False,
            "process": None,
            "alternatives": [],
            "catalog": list_all(),
            "reason": "没有匹配到对应事项，下面是可办理的流程目录，可以直接说事项名",
            "match": {"score": round(best, 3), "coverage": round(coverage, 3)},
        }

    ranked = sorted(range(len(procs)), key=lambda i: scores[i], reverse=True)
    chosen = [i for i in ranked if scores[i] > 0][: max(1, top_n)]
    first = {k: v for k, v in procs[chosen[0]].items() if not k.startswith("_")}

    return {
        "found": True,
        "process": first,
        "alternatives": [
            {"id": procs[i]["id"], "name": procs[i]["name"], "score": round(scores[i] / best, 3)}
            for i in chosen[1:]
        ],
        "catalog": [],
        "reason": "",
        "match": {"score": round(best, 3), "coverage": round(coverage, 3)},
    }
