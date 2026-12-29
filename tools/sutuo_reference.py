"""把规则配置中的常见示例问题转换成带依据的检索结果。"""
from __future__ import annotations

import re

from tools import sutuo_tool

_TOPICS = (
    (r"志愿|时长", r"怎么|如何|材料|证明|规则|多少小时", "practice_volunteer"),
    (r"读书|阅读", r"怎么|如何|材料|证明|规则", "arts_reading"),
    (r"讲座|学术报告", r"怎么|如何|材料|证明|规则", "academic_lecture_attendee"),
)


def lookup(query: str) -> dict | None:
    query = "".join(query.split())
    if re.search(r"新旧|对比|区别|变化|旧版|还差|还缺|够不够|我的|工作量|工号|学号", query):
        return None
    for topic, question, item_id in _TOPICS:
        if re.search(topic, query) and re.search(question, query):
            item = sutuo_tool.ITEMS.get(item_id)
            if item is None:
                return None
            title = sutuo_tool.get_meta()["title"]
            heading = item["name"]
            body = item["proof"]
            return {
                "chunk_id": f"demo-rule-{item_id}", "source": title, "title": title,
                "heading": heading, "heading_path": heading, "clause": item["clause"],
                "doc_role": "policy", "text": body, "snippet": body, "parent_text": "",
                "item_hint": [item_id], "score": 1.0,
            }
    return None
