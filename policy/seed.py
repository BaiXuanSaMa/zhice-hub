# -*- coding: utf-8 -*-
"""离线演示/验收用的政策库 seed（task-27）。

问题：SQLite 演示库刚建好时 policy_documents 是空的，前端「政策库」页打开空白。
做法：读 data/policy/compiled/ 的编译产物（scripts/compile_policy.py 已生成），
用 PolicyStore **幂等** 建档 + 建版本 + 发布：

1. 文案/条款只来自编译产物，**不重新解析、不改规则 JSON**；
2. 同一 pack/doc_no/title 的文档复用，不重复建；
3. 同一 (version_label, source_hash) 的版本复用，不重复建；
4. 已有 current_version 的文档跳过发布（重复执行安全）；
5. 发布遵循契约 §3.2 门禁：缺文号/生效日的文档只能停在 draft，
   返回 publish_blocked 说明（离线演示至少把 workload 发布出来）。

对外函数：
    seed_policy(store=None, packs=None, publish=True) -> dict
    check_seed(store=None) -> dict
CLI：scripts/seed_policy.py（E2 离线验收可调用）。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from policy.models import CompiledDocument, PolicyDocumentMeta
from policy.packs import compiled_dir as default_compiled_dir

SEED_ACTOR = "seed_policy"
REQUIRED_PUBLISH_PACK = "workload"


def _load_index(compiled_root: Path | None = None) -> tuple[dict | None, Path]:
    root = Path(compiled_root) if compiled_root else default_compiled_dir()
    index_path = root / "index.json"
    if not index_path.is_file():
        return None, root
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, root
    if not isinstance(index, dict):
        return None, root
    return index, root


def _load_compiled(root: Path, row: dict) -> CompiledDocument | None:
    artifact = root / str(row.get("artifact") or "")
    if not artifact.is_file():
        return None
    try:
        payload = json.loads(artifact.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    compiled = CompiledDocument.from_dict(payload)
    # 兼容旧产物：meta.source_hash 为空时用索引里的 source_hash 回填
    if not compiled.meta.source_hash:
        compiled.meta.source_hash = str(row.get("source_hash") or "")
    if not compiled.meta.version_label:
        compiled.meta.version_label = "2026.1"
    return compiled


def _find_document(store, meta: PolicyDocumentMeta) -> dict | None:
    doc_no = (meta.doc_no or "").strip() or None
    title = (meta.title or "").strip() or meta.doc_key
    if doc_no:
        return store.find_document(meta.pack, doc_no, None)
    return store.find_document(meta.pack, None, title)


def _matching_version(store, document_id: int, meta: PolicyDocumentMeta) -> dict | None:
    """按 (label, source_hash) 复用；源文件改过后按 source_hash 复用派生版本。"""
    versions = store.list_versions(document_id)
    for version in versions:
        if (
            version.get("version_label") == meta.version_label
            and (version.get("source_hash") or "") == (meta.source_hash or "")
        ):
            return version
    if meta.source_hash:
        for version in versions:
            if (version.get("source_hash") or "") == meta.source_hash:
                return version
    return None


def _create_version(store, meta: PolicyDocumentMeta, compiled: CompiledDocument,
                     document_id: int | None) -> int:
    """建 draft；同一个 version_label 已被旧内容占用时派生稳定后缀，保证可重复执行。"""
    from policy.store import PolicyVersionExistsError

    meta.document_id = document_id
    try:
        return store.create_draft(meta, compiled, created_by=SEED_ACTOR)
    except PolicyVersionExistsError:
        base_label = (meta.version_label or "seed").strip() or "seed"
        suffix = (meta.source_hash or "")[:8] or "updated"
        target_id = document_id
        if target_id is None:
            found = _find_document(store, meta)
            target_id = int(found["id"]) if found else None
        labels = {
            str(version.get("version_label"))
            for version in (store.list_versions(target_id) if target_id else [])
        }
        for index in range(1, 20):
            candidate = base_label + "-" + suffix + ("" if index == 1 else "-" + str(index))
            if candidate in labels:
                continue
            meta.version_label = candidate
            meta.document_id = target_id
            try:
                return store.create_draft(meta, compiled, created_by=SEED_ACTOR)
            except PolicyVersionExistsError:
                labels.add(candidate)
                continue
        raise


def seed_policy(store=None, packs: list[str] | None = None, publish: bool = True,
                compiled_root: str | Path | None = None) -> dict:
    """把编译产物幂等灌入 policy_* 表；返回可 JSON 序列化的摘要。"""
    if store is None:
        from policy.store import PolicyStore

        store = PolicyStore()

    index, root = _load_index(Path(compiled_root) if compiled_root else None)
    result: dict[str, Any] = {
        "ok": False,
        "compiled_root": str(root),
        "documents_total": 0,
        "documents_created": 0,
        "documents_reused": 0,
        "versions_created": 0,
        "versions_reused": 0,
        "published": 0,
        "publish_skipped_existing_current": 0,
        "publish_blocked": [],
        "skipped_packs": [],
        "errors": [],
    }
    if index is None:
        result["errors"].append(
            "缺少编译产物索引：" + str(root / "index.json") + "（先运行 python scripts/compile_policy.py）"
        )
        return result

    wanted = {str(item).strip() for item in (packs or []) if str(item).strip()}
    rows = [row for row in (index.get("documents") or []) if isinstance(row, dict)]
    result["documents_total"] = len(rows)
    workload_seen = False
    workload_published = False

    for row in rows:
        pack = str(row.get("pack") or "")
        doc_key = str(row.get("doc_key") or "")
        if wanted and pack not in wanted:
            result["skipped_packs"].append(pack + "/" + doc_key)
            continue
        if pack == REQUIRED_PUBLISH_PACK:
            workload_seen = True
        compiled = _load_compiled(root, row)
        if compiled is None:
            result["errors"].append("编译产物缺失或损坏：" + str(row.get("artifact")))
            continue

        meta = compiled.meta
        existing = _find_document(store, meta)
        if existing is None:
            version_id = _create_version(store, meta, compiled, None)
            document_id = int(store.get_version(version_id)["document_id"])
            result["documents_created"] += 1
            result["versions_created"] += 1
        else:
            document_id = int(existing["id"])
            result["documents_reused"] += 1
            matched = _matching_version(store, document_id, meta)
            if matched is None:
                version_id = _create_version(store, meta, compiled, document_id)
                result["versions_created"] += 1
            else:
                version_id = int(matched["id"])
                result["versions_reused"] += 1

        if not publish:
            continue
        current = store.current_version(document_id)
        if current is not None:
            # task-27：已有 current_version 直接跳过，重复执行安全
            result["publish_skipped_existing_current"] += 1
            if pack == REQUIRED_PUBLISH_PACK:
                workload_published = True
            continue
        published = store.publish(version_id, actor=SEED_ACTOR)
        if published.get("ok"):
            result["published"] += 1
            if pack == REQUIRED_PUBLISH_PACK:
                workload_published = True
        else:
            result["publish_blocked"].append({
                "pack": pack,
                "doc_key": doc_key,
                "document_id": document_id,
                "version_id": version_id,
                "problems": published.get("problems") or [published.get("error")],
            })

    if publish and wanted and REQUIRED_PUBLISH_PACK not in wanted:
        # 只 seed 其它 pack 时不做 workload 硬校验
        pass
    elif publish and workload_seen and not workload_published:
        result["errors"].append("workload 政策未发布成功，离线政策库将没有已发布文档")
    elif publish and not workload_seen and not wanted:
        result["errors"].append("编译产物中没有 workload 政策，无法满足离线演示最低要求")

    result["ok"] = not result["errors"]
    return result


def check_seed(store=None) -> dict:
    """校验 seed 结果：有文档、workload 已发布、published 文档都有 current_version。"""
    if store is None:
        from policy.store import PolicyStore

        store = PolicyStore()
    documents = store.list_documents()
    problems: list[str] = []
    published_documents: list[dict] = []
    if not documents:
        problems.append("policy_documents 为空：请运行 python scripts/seed_policy.py")
    for document in documents:
        if document.get("status") != "published":
            continue
        current = store.current_version(document["id"])
        if current is None or current.get("status") != "published":
            problems.append("文档 " + str(document.get("title")) + " 标记 published 但没有 current_version")
            continue
        published_documents.append({
            "document_id": document["id"],
            "pack": document.get("pack"),
            "title": document.get("title"),
            "version_label": current.get("version_label"),
            "clause_count": current.get("clause_count"),
        })
    if not any(item["pack"] == REQUIRED_PUBLISH_PACK for item in published_documents):
        problems.append("workload 政策没有已发布版本（离线演示至少需要一个已发布文档）")
    return {
        "ok": not problems,
        "problems": problems,
        "documents": len(documents),
        "published_documents": published_documents,
        "drafts": len(documents) - len(published_documents),
    }


def rule_json_hashes() -> dict[str, str]:
    """规则 JSON 指纹（seed 前后应保持不变，证明 seed 不改规则）。"""
    from policy.packs import BASE_DIR

    hashes: dict[str, str] = {}
    rules_dir = BASE_DIR / "config" / "rules"
    if rules_dir.is_dir():
        for path in sorted(rules_dir.glob("*.json")):
            hashes[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashes


__all__ = ["seed_policy", "check_seed", "rule_json_hashes", "SEED_ACTOR",
           "REQUIRED_PUBLISH_PACK"]
