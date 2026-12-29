# -*- coding: utf-8 -*-
"""教师工作指引（v2 契约 3.3）：playbook 步骤 + 条款引用。

playbook 存在 data/policy/packs/playbooks.json，步骤里的 clause_refs 不写死
clause_key（编译后 key 带 order，重编译会变），而是写"查找条件"：
  {"pack": "sutuo", "contains": "活动开展前一周"}
  {"pack": "sutuo", "article": "第九条"}
  {"pack": "workload", "heading_contains": "指导教师工作量"}
生成指引时用检索索引把条件解析成真实 clause_key + 引用来源；解析不到的
ref 不会静默丢失，而是进 warnings（check_policy 会提示待补）。

首批 4 个 playbook（契约 3.3）：sutuo_activity_apply / sutuo_credit_review /
workload_statistics / dachuang_closeout。
"""
from __future__ import annotations

from typing import Any

from policy.packs import load_playbooks, playbook_list, PLAYBOOK_IDS
from policy.retrieval import get_index, search

_FALLBACK_TITLE = "通用政策指引"


def _normalize_playbook(raw: dict, version: str = "") -> dict:
    return {
        "playbook_id": str(raw.get("id") or "").strip(),
        "title": str(raw.get("title") or "").strip(),
        "audience": str(raw.get("audience") or "").strip(),
        "deadline": raw.get("deadline"),
        "task_keywords": [str(item) for item in (raw.get("task_keywords") or [])],
        "versions": version,
    }


def list_playbooks() -> list[dict]:
    """列出全部工作指引（不含大段步骤，供目录页/接口使用）。"""
    data = load_playbooks()
    version = str(data.get("version") or "")
    result: list[dict] = []
    for raw in data.get("playbooks") or []:
        item = _normalize_playbook(raw, version)
        if not item["playbook_id"]:
            continue
        item["step_count"] = len(raw.get("steps") or [])
        item["risk_count"] = len(raw.get("risks") or [])
        result.append(item)
    return result


def get_playbook(playbook_id: str) -> dict | None:
    for raw in playbook_list():
        if str(raw.get("id") or "") == playbook_id:
            return raw
    return None


def _match_playbook(task: str) -> tuple[dict | None, list[str]]:
    """按 playbook_id / 关键词匹配；返回 (playbook, 命中的关键词)。"""
    task = (task or "").strip()
    if not task:
        return None, []
    for raw in playbook_list():
        if str(raw.get("id") or "") == task:
            return raw, [task]
    best: dict | None = None
    best_keywords: list[str] = []
    for raw in playbook_list():
        keywords = [str(item) for item in (raw.get("task_keywords") or []) if str(item).strip()]
        matched = [keyword for keyword in keywords if keyword in task]
        if not matched:
            continue
        score = sum(len(keyword) for keyword in matched)
        if best is None or score > sum(len(keyword) for keyword in best_keywords):
            best = raw
            best_keywords = matched
    return best, best_keywords


def _resolve_refs(refs: list[Any], index) -> tuple[list[str], list[dict], list[str]]:
    clause_keys: list[str] = []
    citations: list[dict] = []
    warnings: list[str] = []
    for ref in refs or []:
        if isinstance(ref, dict):
            spec = ref
        else:
            spec = {"contains": str(ref)}
        pack = str(spec.get("pack") or "").strip() or None
        hits = index.find_clauses(
            pack=pack,
            contains=str(spec.get("contains") or "").strip() or None,
            article=str(spec.get("article") or "").strip() or None,
            heading_contains=str(spec.get("heading_contains") or "").strip() or None,
            limit=int(spec.get("limit") or 2),
        )
        if not hits:
            warnings.append("clause_ref 未解析：" + str(spec))
            continue
        for hit in hits:
            key = str(hit.get("clause_key") or "")
            if key and key not in clause_keys:
                clause_keys.append(key)
                citations.append({
                    "source": hit.get("source", ""),
                    "heading": hit.get("heading_path") or hit.get("heading", ""),
                    "clause": hit.get("clause", ""),
                    "score": hit.get("score", 1.0),
                    "snippet": hit.get("snippet", ""),
                })
    return clause_keys, citations, warnings


def _steps_of(raw: dict, index) -> tuple[list[dict], list[dict], list[str]]:
    steps: list[dict] = []
    citations: list[dict] = []
    warnings: list[str] = []
    for step in raw.get("steps") or []:
        if not isinstance(step, dict):
            continue
        clause_refs, ref_citations, ref_warnings = _resolve_refs(step.get("clause_refs") or [], index)
        citations.extend(ref_citations)
        warnings.extend(ref_warnings)
        steps.append({
            "title": str(step.get("title") or "").strip(),
            "detail": str(step.get("detail") or "").strip(),
            "deadline": step.get("deadline"),
            "materials": [str(item) for item in (step.get("materials") or [])],
            "clause_refs": clause_refs,
            "tool": str(step.get("tool") or "policy_search"),
        })
    return steps, citations, warnings


def _merge_citations(primary: list[dict], extra: list[dict], limit: int = 8) -> list[dict]:
    merged: list[dict] = []
    seen: set[tuple] = set()
    for citation in list(primary) + list(extra):
        key = (citation.get("source"), citation.get("clause"), citation.get("snippet"))
        if key in seen:
            continue
        seen.add(key)
        merged.append(citation)
        if len(merged) >= limit:
            break
    return merged


def generate_guidance(task: str, context: dict | None = None) -> dict:
    """生成教师工作指引；未匹配到 playbook 时退回"通用指引 + 检索结果"。"""
    task = (task or "").strip()
    context = dict(context or {})
    raw, matched_keywords = _match_playbook(task)
    index = get_index()

    if raw is None:
        hits = search(task, top_k=3) if task else []
        citations = [
            {
                "source": hit.get("source", ""),
                "heading": hit.get("heading_path") or hit.get("heading", ""),
                "clause": hit.get("clause", ""),
                "score": hit.get("score", 0.0),
                "snippet": hit.get("snippet", ""),
            }
            for hit in hits
        ]
        steps = [
            {
                "title": "检索相关制度条款",
                "detail": "先按关键词定位制度原文；下方引用为最相关的条款，确认适用范围后再办理。",
                "deadline": None,
                "materials": [],
                "clause_refs": [hit.get("clause_key", "") for hit in hits if hit.get("clause_key")],
                "tool": "policy_search",
            },
            {
                "title": "联系归口部门确认",
                "detail": "未匹配到专项工作指引，建议联系创新创业学院或相应归口部门确认办理口径。",
                "deadline": None,
                "materials": ["事项说明", "相关证明材料"],
                "clause_refs": [],
                "tool": "",
            },
        ]
        return {
            "playbook_id": "",
            "title": _FALLBACK_TITLE,
            "audience": "教师 / 二级单位工作人员",
            "deadline": None,
            "steps": steps,
            "risks": ["未匹配到专项工作指引，制度口径请以归口部门答复为准"],
            "citations": citations,
            "matched_keywords": matched_keywords,
            "warnings": [] if hits else ["检索未命中，未生成可引用条款"],
        }

    steps, citations, warnings = _steps_of(raw, index)
    if not steps:
        warnings.append("playbook 没有可用步骤：" + str(raw.get("id")))
    extra_hits = search(task, top_k=2) if task else []
    extra_citations = [
        {
            "source": hit.get("source", ""),
            "heading": hit.get("heading_path") or hit.get("heading", ""),
            "clause": hit.get("clause", ""),
            "score": hit.get("score", 0.0),
            "snippet": hit.get("snippet", ""),
        }
        for hit in extra_hits
    ]
    return {
        "playbook_id": str(raw.get("id") or ""),
        "title": str(raw.get("title") or ""),
        "audience": str(raw.get("audience") or ""),
        "deadline": raw.get("deadline"),
        "steps": steps,
        "risks": [str(item) for item in (raw.get("risks") or [])],
        "citations": _merge_citations(citations, extra_citations),
        "matched_keywords": matched_keywords,
        "warnings": warnings,
        "context": context,
    }


__all__ = ["PLAYBOOK_IDS", "list_playbooks", "get_playbook", "generate_guidance"]
