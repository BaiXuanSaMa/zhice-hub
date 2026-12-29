# -*- coding: utf-8 -*-
"""编译产物（data/policy/compiled）的构建 / 写入 / 校验。

产物结构：
  data/policy/compiled/index.json                -> 产物索引（检索/check 的唯一入口）
  data/policy/compiled/<pack>/<源文件 stem>.json -> 单篇 CompiledDocument + 校验信息

为什么要 content_hash：仅比较源文件 SHA256 只能发现"源改了"，
但 parser_version 升级 / 编译器逻辑变化也会改变解析结果，所以产物里同时
记录"规范化内容哈希"，check_policy 用它判断产物是否与当前编译器一致。

本模块只被 scripts/compile_policy.py 与 scripts/check_policy.py 调用；
检索侧（policy/retrieval.py）只读不写。
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from policy.compiler import compile_file, sha256_hex, validate_compiled
from policy.models import PARSER_VERSION
from policy.packs import (
    compiled_dir,
    iter_doc_specs,
    load_playbooks,
    load_packs,
    spec_available,
    spec_meta,
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def artifact_relpath(spec: dict) -> str:
    return spec["pack"] + "/" + Path(spec["source"]).stem + ".json"


def content_digest(compiled) -> str:
    """规范化内容哈希：只包含条款/表格的结构与文本，不含时间戳。"""
    payload = {
        "meta": {
            "pack": compiled.meta.pack,
            "title": compiled.meta.title,
            "doc_no": compiled.meta.doc_no,
            "issuer": compiled.meta.issuer,
            "effective_date": compiled.meta.effective_date,
            "source_filename": compiled.meta.source_filename,
            "doc_key": compiled.meta.doc_key,
            "role": compiled.meta.role,
            "version_label": compiled.meta.version_label,
        },
        "clauses": [
            [clause.clause_key, clause.article_no, clause.heading_path, clause.text,
             clause.page_from, clause.page_to, clause.clause_type, clause.order_index]
            for clause in compiled.clauses
        ],
        "tables": [
            [table.table_id, table.caption, table.headers, table.rows, table.page, table.order_index]
            for table in compiled.tables
        ],
        "warnings": [warning for warning in compiled.warnings if warning.startswith("[table_")],
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _build_one(spec: dict) -> dict:
    path = Path(spec["source_path"])
    data = path.read_bytes()
    compiled = compile_file(path.name, data, spec_meta(spec))
    report = validate_compiled(compiled)
    payload = compiled.to_dict()
    payload.update({
        "pack": spec["pack"],
        "doc_key": spec["doc_key"],
        "source_hash": compiled.meta.source_hash,
        "content_hash": content_digest(compiled),
        "parser_version": compiled.meta.parser_version,
        "compiled_at": _now_iso(),
    })
    return {
        "spec": spec,
        "compiled": compiled,
        "payload": payload,
        "report": report,
        "artifact": artifact_relpath(spec),
    }


def build_all(pack: str | None = None, include_optional: bool = True) -> dict:
    """编译全部（或指定 pack）文档，返回内存结果，不写盘。"""
    artifacts: list[dict] = []
    missing: list[dict] = []
    warnings: list[str] = []
    errors: list[dict] = []

    specs = iter_doc_specs(include_optional=include_optional)
    if pack:
        specs = [spec for spec in specs if spec["pack"] == pack]

    for spec in specs:
        if not spec_available(spec):
            entry = {
                "pack": spec["pack"],
                "doc_key": spec["doc_key"],
                "source": spec["source"],
                "required": spec["required"],
            }
            if spec["required"]:
                missing.append(entry)
            else:
                warnings.append("可选来源暂缺（不影响 check）：" + spec["source"])
            continue
        try:
            artifacts.append(_build_one(spec))
        except Exception as exc:  # noqa: BLE001 - 单篇失败要汇总成报告，不能整体抛
            errors.append({
                "pack": spec["pack"],
                "doc_key": spec["doc_key"],
                "source": spec["source"],
                "error": str(exc),
                "problems": getattr(exc, "problems", []),
            })

    documents: list[dict] = []
    for item in artifacts:
        spec = item["spec"]
        report = item["report"]
        if not report.ok:
            errors.extend({
                "pack": spec["pack"],
                "doc_key": spec["doc_key"],
                "source": spec["source"],
                "error": issue.message,
                "issue_code": issue.code,
            } for issue in report.errors)
        for issue in report.warnings:
            prefix = "[发布门禁] " if issue.publish_blocking else "[提示] "
            warnings.append(prefix + spec["doc_key"] + "：" + issue.message)
        documents.append({
            "pack": spec["pack"],
            "doc_key": spec["doc_key"],
            "source_filename": Path(spec["source"]).name,
            "source_hash": item["payload"]["source_hash"],
            "title": spec["title"],
            "doc_no": spec["doc_no"],
            "role": spec["role"],
            "artifact": item["artifact"],
            "clause_count": len(item["compiled"].clauses),
            "table_count": len(item["compiled"].tables),
            "content_hash": item["payload"]["content_hash"],
            "parser_version": item["payload"]["parser_version"],
            "warnings": list(item["compiled"].warnings),
            "published": False,
        })

    playbooks = load_playbooks()
    index = {
        "generated_at": _now_iso(),
        "parser_version": PARSER_VERSION,
        "packs": [
            {"pack": p["pack"], "title": p.get("title", ""), "version": p.get("version", "")}
            for p in load_packs()
        ],
        "playbooks_version": playbooks.get("version", ""),
        "documents": documents,
    }
    return {
        "index": index,
        "artifacts": artifacts,
        "missing": missing,
        "warnings": warnings,
        "errors": errors,
    }


def write_all(pack: str | None = None, include_optional: bool = True) -> dict:
    """编译并写盘；有错误也把可用的产物写出来，由调用方决定退出码。"""
    result = build_all(pack=pack, include_optional=include_optional)
    root = compiled_dir()
    root.mkdir(parents=True, exist_ok=True)
    for item in result["artifacts"]:
        target = root / item["artifact"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(item["payload"], ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    (root / "index.json").write_text(
        json.dumps(result["index"], ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    result["written"] = [str(root / item["artifact"]) for item in result["artifacts"]]
    result["index_file"] = str(root / "index.json")
    return result


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def load_index() -> dict | None:
    return _read_json(compiled_dir() / "index.json")


def compare_existing(result: dict) -> dict:
    """把刚编译的结果与磁盘产物比较，返回差异报告。"""
    root = compiled_dir()
    problems: list[str] = []
    stale: list[str] = []
    existing_index = load_index()
    if not existing_index:
        problems.append("缺少编译产物索引：" + str(root / "index.json") + "（请运行 python scripts/compile_policy.py）")
        return {"problems": problems, "stale": stale}

    existing_docs = {
        (row.get("pack"), row.get("doc_key")): row
        for row in (existing_index.get("documents") or [])
        if isinstance(row, dict)
    }
    built_keys = set()
    for item in result["artifacts"]:
        spec = item["spec"]
        key = (spec["pack"], spec["doc_key"])
        built_keys.add(key)
        row = existing_docs.get(key)
        target = root / item["artifact"]
        if row is None:
            problems.append("索引中缺少文档：" + str(key))
            continue
        if not target.is_file():
            problems.append("缺少编译产物文件：" + str(target))
            continue
        payload = _read_json(target) or {}
        if payload.get("source_hash") != item["payload"]["source_hash"]:
            stale.append(spec["source"] + "（源文件已变更）")
        elif payload.get("content_hash") != item["payload"]["content_hash"]:
            stale.append(spec["source"] + "（解析结果与当前编译器不一致，parser_version=" + PARSER_VERSION + "）")
        elif payload.get("parser_version") != item["payload"]["parser_version"]:
            stale.append(spec["source"] + "（parser_version 不一致）")
        if row.get("content_hash") != item["payload"]["content_hash"]:
            if spec["source"] not in " ".join(stale):
                stale.append(spec["source"] + "（索引记录与产物不一致）")
    for key in existing_docs:
        if key not in built_keys and key[0] != "":
            problems.append("索引中存在已下线文档：" + str(key))
    if stale:
        problems.append("编译产物过期：" + "；".join(stale))
    if not result["artifacts"]:
        problems.append("没有任何文档被成功编译")
    for error in result["errors"]:
        problems.append("编译失败：" + str(error.get("source")) + "：" + str(error.get("error")))
    for item in result["missing"]:
        problems.append("缺少必填来源文件：" + str(item.get("source")))
    return {"problems": problems, "stale": stale}


def check_all(pack: str | None = None) -> dict:
    """check_policy 的编译产物检查：是否齐全、是否最新、是否有结构性错误。"""
    result = build_all(pack=pack)
    compare = compare_existing(result)
    publish_blockers: list[str] = []
    for item in result["artifacts"]:
        report = item["report"]
        if not report.can_publish:
            publish_blockers.append(
                item["spec"]["doc_key"] + "：" + "；".join(report.messages(only_blocking=True))
            )
    return {
        "ok": not compare["problems"],
        "problems": compare["problems"],
        "warnings": result["warnings"],
        "publish_blockers": publish_blockers,
        "documents": len(result["artifacts"]),
    }
