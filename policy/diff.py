# -*- coding: utf-8 -*-
"""政策版本差异（v2 契约 3.2）：条款增删改移 + 数值变化 + 表格行变化。

diff 只吃规范化后的 dict（CompiledDocument.to_dict() 或 PolicyStore.get_version()
的返回），因此可以离线单测，也不依赖数据库。

输出是机器可读 JSON（PolicyDiff 是 dict 子类，可直接 json.dumps）：
  {added: [clause_key], removed: [clause_key],
   changed: [{clause_key, old, new, fields, numeric_changes}],
   moved: [{old_clause_key, new_clause_key, text_preview}],
   table_changes: [{table_id, change, ...}],
   affected_packs: [pack], rule_hints: [{pack, file, note}],
   summary: {added, removed, changed, moved, tables}}

注意：diff 只给"受影响的规则文件"提示，**不自动修改**
config/rules/sutuo_rules.json / teacher_workload.json（契约 3.2 明确要求）。
"""
from __future__ import annotations

import difflib
import json
import re
from typing import Any

from policy.models import CompiledDocument

_NUMBER_RE = re.compile(r"-?\d+(?:\.\d+)?")

# pack -> 可能需要人工同步的规则文件；None 表示该包没有对应规则 JSON
_RULE_FILES = {
    "sutuo": "config/rules/sutuo_rules.json",
    "sutuo_diff": "config/rules/sutuo_diff.json",
    "workload": "config/rules/teacher_workload.json",
    "dachuang": None,
    "handbook": None,
}


class PolicyDiff(dict):
    """PolicyDiff：契约对象，同时是 dict，便于直接 JSON 序列化。"""

    FIELDS = ("added", "removed", "changed", "moved", "table_changes",
              "affected_packs", "rule_hints", "summary")

    def __init__(self, **data: Any):
        payload = {field: data.get(field, [] if field != "summary" else {}) for field in self.FIELDS}
        super().__init__(payload)

    def __getattr__(self, item: str) -> Any:
        try:
            return self[item]
        except KeyError as exc:  # pragma: no cover - 只有拼错字段才会走到
            raise AttributeError(item) from exc

    def to_dict(self) -> dict:
        return dict(self)

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(dict(self), ensure_ascii=False, indent=indent)

    def is_empty(self) -> bool:
        return not any(self[field] for field in ("added", "removed", "changed", "moved", "table_changes"))


def _normalize_doc(value: Any) -> dict:
    if isinstance(value, CompiledDocument):
        return value.to_dict()
    if isinstance(value, dict):
        if "meta" in value or "clauses" in value:
            return value
        nested = value.get("compiled")
        if isinstance(nested, dict):
            return nested
    return {"meta": {}, "clauses": [], "tables": []}


def _clause_map(doc: dict) -> dict[str, dict]:
    rows: dict[str, dict] = {}
    for clause in doc.get("clauses") or []:
        key = str(clause.get("clause_key") or "")
        if not key:
            continue
        rows[key] = {
            "clause_key": key,
            "text": str(clause.get("text") or ""),
            "article_no": str(clause.get("article_no") or ""),
            "heading_path": str(clause.get("heading_path") or ""),
            "clause_type": str(clause.get("clause_type") or ""),
            "order_index": int(clause.get("order_index") or 0),
        }
    return rows


def _table_map(doc: dict) -> dict[str, dict]:
    rows: dict[str, dict] = {}
    for table in doc.get("tables") or []:
        key = str(table.get("table_id") or "")
        if not key:
            continue
        rows[key] = {
            "table_id": key,
            "caption": str(table.get("caption") or ""),
            "headers": [str(cell) for cell in (table.get("headers") or [])],
            "rows": [[str(cell) for cell in row] for row in (table.get("rows") or [])],
        }
    return rows


def _norm(text: str) -> str:
    return " ".join(str(text or "").split())


def _numbers(text: str) -> list[str]:
    return _NUMBER_RE.findall(str(text or ""))


def _numeric_changes(old_text: str, new_text: str) -> list[dict]:
    """按数值 token 序列做 diff，给出"哪个数从多少变成多少"。"""
    old_numbers = _numbers(old_text)
    new_numbers = _numbers(new_text)
    if old_numbers == new_numbers:
        return []
    matcher = difflib.SequenceMatcher(a=old_numbers, b=new_numbers)
    changes: list[dict] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        old_slice = old_numbers[i1:i2]
        new_slice = new_numbers[j1:j2]
        width = max(len(old_slice), len(new_slice))
        for offset in range(width):
            changes.append({
                "old": old_slice[offset] if offset < len(old_slice) else None,
                "new": new_slice[offset] if offset < len(new_slice) else None,
            })
    return changes


def _row_text(row: list[str]) -> str:
    return " | ".join(_norm(cell) for cell in row)


def _changed_rows(old_rows: list[list[str]], new_rows: list[list[str]]) -> list[dict]:
    old_texts = [_row_text(row) for row in old_rows]
    new_texts = [_row_text(row) for row in new_rows]
    if old_texts == new_texts:
        return []
    matcher = difflib.SequenceMatcher(a=old_texts, b=new_texts)
    changes: list[dict] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        old_slice = old_rows[i1:i2]
        new_slice = new_rows[j1:j2]
        width = max(len(old_slice), len(new_slice))
        for offset in range(width):
            old_row = old_slice[offset] if offset < len(old_slice) else None
            new_row = new_slice[offset] if offset < len(new_slice) else None
            changes.append({
                "row_index": j1 + offset,
                "old": old_row,
                "new": new_row,
                "numeric_changes": _numeric_changes(_row_text(old_row or []), _row_text(new_row or [])),
            })
    return changes


def _table_changes(old_tables: dict[str, dict], new_tables: dict[str, dict]) -> list[dict]:
    changes: list[dict] = []
    for table_id in old_tables:
        if table_id not in new_tables:
            changes.append({
                "table_id": table_id,
                "caption": old_tables[table_id]["caption"],
                "change": "removed",
                "rows_removed": len(old_tables[table_id]["rows"]),
            })
    for table_id in new_tables:
        if table_id not in old_tables:
            changes.append({
                "table_id": table_id,
                "caption": new_tables[table_id]["caption"],
                "change": "added",
                "rows_added": len(new_tables[table_id]["rows"]),
            })
            continue
        old_table = old_tables[table_id]
        new_table = new_tables[table_id]
        header_changed = [c for c in old_table["headers"]] != [c for c in new_table["headers"]]
        rows_changed = _changed_rows(old_table["rows"], new_table["rows"])
        caption_changed = _norm(old_table["caption"]) != _norm(new_table["caption"])
        if not (header_changed or rows_changed or caption_changed):
            continue
        entry = {
            "table_id": table_id,
            "caption": new_table["caption"] or old_table["caption"],
            "change": "changed",
            "caption_changed": {
                "old": old_table["caption"],
                "new": new_table["caption"],
            } if caption_changed else None,
            "header_changed": {
                "old": old_table["headers"],
                "new": new_table["headers"],
            } if header_changed else None,
            "rows_changed": rows_changed,
        }
        changes.append(entry)
    return changes


def _affected_packs(meta_old: dict, meta_new: dict) -> list[str]:
    packs: list[str] = []
    for meta in (meta_old, meta_new):
        pack = str((meta or {}).get("pack") or "").strip()
        if pack and pack not in packs:
            packs.append(pack)
    return packs


def _rule_hints(packs: list[str]) -> list[dict]:
    hints: list[dict] = []
    for pack in packs:
        file = _RULE_FILES.get(pack)
        if file:
            hints.append({
                "pack": pack,
                "file": file,
                "note": "规则 JSON 不自动修改：确认差异后人工同步并跑 scripts/check_rules.py --check / check_policy.py --check",
            })
        else:
            hints.append({"pack": pack, "file": "", "note": "该政策包没有对应规则 JSON"})
    return hints


def diff_versions(old: Any, new: Any) -> PolicyDiff:
    """比较两个版本（CompiledDocument / dict），返回 PolicyDiff。"""
    old_doc = _normalize_doc(old)
    new_doc = _normalize_doc(new)
    old_clauses = _clause_map(old_doc)
    new_clauses = _clause_map(new_doc)

    old_texts = {_norm(clause["text"]): key for key, clause in old_clauses.items()}
    new_texts = {_norm(clause["text"]): key for key, clause in new_clauses.items()}

    moved: list[dict] = []
    moved_old_keys: set[str] = set()
    moved_new_keys: set[str] = set()
    removed_candidates = [key for key in old_clauses if key not in new_clauses]
    added_candidates = [key for key in new_clauses if key not in old_clauses]
    for old_key in removed_candidates:
        text = _norm(old_clauses[old_key]["text"])
        new_key = new_texts.get(text)
        if new_key and new_key in added_candidates and new_key not in moved_new_keys:
            moved.append({
                "old_clause_key": old_key,
                "new_clause_key": new_key,
                "text_preview": text[:60],
            })
            moved_old_keys.add(old_key)
            moved_new_keys.add(new_key)

    added = [
        key for key in new_clauses
        if key not in old_clauses and key not in moved_new_keys
    ]
    removed = [
        key for key in old_clauses
        if key not in new_clauses and key not in moved_old_keys
    ]

    changed: list[dict] = []
    for key in new_clauses:
        if key not in old_clauses:
            continue
        old_clause = old_clauses[key]
        new_clause = new_clauses[key]
        if _norm(old_clause["text"]) == _norm(new_clause["text"]):
            if old_clause["heading_path"] != new_clause["heading_path"]:
                changed.append({
                    "clause_key": key,
                    "old": old_clause["text"],
                    "new": new_clause["text"],
                    "fields": ["heading_path"],
                    "old_heading_path": old_clause["heading_path"],
                    "new_heading_path": new_clause["heading_path"],
                    "numeric_changes": [],
                })
            continue
        fields = ["text"]
        if old_clause["heading_path"] != new_clause["heading_path"]:
            fields.append("heading_path")
        if old_clause["article_no"] != new_clause["article_no"]:
            fields.append("article_no")
        changed.append({
            "clause_key": key,
            "old": old_clause["text"],
            "new": new_clause["text"],
            "fields": fields,
            "old_heading_path": old_clause["heading_path"],
            "new_heading_path": new_clause["heading_path"],
            "numeric_changes": _numeric_changes(old_clause["text"], new_clause["text"]),
        })

    old_tables = _table_map(old_doc)
    new_tables = _table_map(new_doc)
    tables = _table_changes(old_tables, new_tables)
    packs = _affected_packs(old_doc.get("meta") or {}, new_doc.get("meta") or {})

    return PolicyDiff(
        added=added,
        removed=removed,
        changed=changed,
        moved=moved,
        table_changes=tables,
        affected_packs=packs,
        rule_hints=_rule_hints(packs),
        summary={
            "added": len(added),
            "removed": len(removed),
            "changed": len(changed),
            "moved": len(moved),
            "table_changes": len(tables),
        },
    )
