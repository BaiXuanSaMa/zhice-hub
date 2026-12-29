# -*- coding: utf-8 -*-
"""政策 diff 测试：条款增删改移、数值变化、表格行变化、受影响 pack 提示。"""
from __future__ import annotations

import json

from policy.compiler import compile_markdown
from policy.diff import PolicyDiff, diff_versions
from policy.models import CompiledDocument

META = {
    "pack": "sutuo",
    "title": "测试办法",
    "doc_no": "示例〔2026〕99号",
    "issuer": "测试学院",
    "effective_date": "2026-01-01",
    "doc_key": "test_policy",
    "version_label": "2026.1",
}


def _doc(*sections: tuple[str, list[str]], meta: dict | None = None) -> CompiledDocument:
    """按 (条标题, 条款列表) 拼 Markdown；条号写在标题里，clause_key 才会带条款号。"""
    parts: list[str] = ["# 测试办法\n"]
    for heading, items in sections:
        parts.append("\n## " + heading + "\n\n")
        for item in items:
            parts.append("- " + item + "\n")
    return compile_markdown("".join(parts), dict(meta or META))


def test_added_removed_changed():
    old = _doc(
        ("第一条 总则", ["甲规定。"]),
        ("第二条 范围", ["乙规定。"]),
        ("第三条 程序", ["丙规定。"]),
    )
    new = _doc(
        ("第一条 总则", ["甲规定。"]),
        ("第二条 范围", ["乙规定（修订）。"]),
        ("第四条 附则", ["丁规定。"]),
    )
    diff = diff_versions(old, new)
    assert isinstance(diff, PolicyDiff)
    assert len(diff["removed"]) == 1
    assert len(diff["added"]) == 1
    assert len(diff["changed"]) == 1
    assert "第三条" in diff["removed"][0] or diff["removed"][0].endswith(":3")
    assert "第四条" in diff["added"][0]
    changed = diff["changed"][0]
    assert "乙规定" in changed["old"] and "乙规定（修订）" in changed["new"]
    assert changed["fields"] == ["text"]
    assert diff["summary"] == {"added": 1, "removed": 1, "changed": 1, "moved": 0, "table_changes": 0}


def test_numeric_changes_reported():
    old = _doc(("第二条 计分", ["省级一等奖 5 分，国家级一等奖 7 分。"]))
    new = _doc(("第二条 计分", ["省级一等奖 6 分，国家级一等奖 7 分。"]))
    diff = diff_versions(old, new)
    changed = diff["changed"][0]
    assert changed["numeric_changes"], "分值变化必须给出 numeric_changes"
    pair = changed["numeric_changes"][0]
    assert pair["old"] == "5" and pair["new"] == "6"


def test_moved_clause_detected():
    old = _doc(("第一条 甲", ["甲内容。"]), ("第二条 乙", ["乙内容。"]))
    new = _doc(("第二条 乙", ["乙内容。"]), ("第一条 甲", ["甲内容。"]))
    diff = diff_versions(old, new)
    assert len(diff["moved"]) == 2, diff
    assert diff["added"] == [] and diff["removed"] == []
    assert diff["summary"]["moved"] == 2


def test_table_changes():
    from policy.models import PolicyTable

    old = _doc(("第二条 计分", ["按下列表格计分。"]))
    new = _doc(("第二条 计分", ["按下列表格计分。"]))
    old.tables = [PolicyTable(table_id="t1", caption="表 1 分值", headers=["级别", "分值"],
                              rows=[["国家级", "7"], ["省级", "5"]])]
    new.tables = [PolicyTable(table_id="t1", caption="表 1 分值", headers=["级别", "分值"],
                              rows=[["国家级", "8"], ["省级", "5"], ["市级", "3"]])]
    diff = diff_versions(old, new)
    assert len(diff["table_changes"]) == 1
    change = diff["table_changes"][0]
    assert change["change"] == "changed"
    assert any(row["numeric_changes"] for row in change["rows_changed"])


def test_table_added_and_removed():
    from policy.models import PolicyTable

    old = _doc(("第一条 总则", ["甲规定。"]))
    new = _doc(("第一条 总则", ["甲规定。"]))
    old.tables = [PolicyTable(table_id="t1", caption="表 1", headers=["级别"], rows=[["国家级"]])]
    new.tables = [PolicyTable(table_id="t2", caption="表 2", headers=["级别"], rows=[["省级"]])]
    diff = diff_versions(old, new)
    changes = {item["change"] for item in diff["table_changes"]}
    assert changes == {"added", "removed"}


def test_affected_packs_and_rule_hints():
    meta = dict(META, pack="workload", doc_key="wl")
    old = _doc(("第一条 计分", ["国家级 4000 分。"]), meta=meta)
    new = _doc(("第一条 计分", ["国家级 5000 分。"]), meta=meta)
    diff = diff_versions(old, new)
    assert diff["affected_packs"] == ["workload"]
    assert diff["rule_hints"][0]["file"] == "config/rules/teacher_workload.json"
    assert "不自动修改" in diff["rule_hints"][0]["note"]


def test_diff_is_json_serializable_and_empty_ok():
    doc = _doc(("第一条 总则", ["甲规定。"]))
    empty = diff_versions(doc, doc)
    assert empty.is_empty()
    assert empty["added"] == [] and empty["changed"] == []
    text = diff_versions(doc, _doc(("第一条 总则", ["乙规定。"]))).to_json()
    payload = json.loads(text)
    assert payload["changed"][0]["new"] == "乙规定。"
    assert isinstance(empty.to_dict(), dict)


def test_diff_accepts_dict_versions():
    old = _doc(("第一条 总则", ["甲规定。"])).to_dict()
    new = _doc(("第一条 总则", ["乙规定。"])).to_dict()
    diff = diff_versions(old, new)
    assert len(diff["changed"]) == 1
