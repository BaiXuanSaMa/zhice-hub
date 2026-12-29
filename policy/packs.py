# -*- coding: utf-8 -*-
"""政策包清单与路径解析（data/policy/packs）。

一个 pack 是一个制度包（sutuo / workload / dachuang / handbook），
包里声明若干文档元信息（文号、生效日、来源文件、角色），
编译脚本按清单逐个编译；检索按 pack / doc_role 过滤。

本模块只读文件，不写任何东西；路径可用环境变量覆盖，方便单测：
  POLICY_PACKS_DIR     默认 campus-agent/data/policy/packs
  POLICY_COMPILED_DIR  默认 campus-agent/data/policy/compiled
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_PACKS_DIR = BASE_DIR / "data" / "policy" / "packs"
DEFAULT_COMPILED_DIR = BASE_DIR / "data" / "policy" / "compiled"

PLAYBOOKS_FILE = "playbooks.json"
PLAYBOOK_IDS = (
    "sutuo_activity_apply",
    "sutuo_credit_review",
    "workload_statistics",
    "dachuang_closeout",
)


def packs_dir() -> Path:
    return Path(os.getenv("POLICY_PACKS_DIR") or DEFAULT_PACKS_DIR)


def compiled_dir() -> Path:
    return Path(os.getenv("POLICY_COMPILED_DIR") or DEFAULT_COMPILED_DIR)


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def load_packs() -> list[dict]:
    """读取 data/policy/packs/*.json（跳过 playbooks.json 与 _ 开头文件）。"""
    root = packs_dir()
    if not root.exists():
        return []
    packs: list[dict] = []
    for path in sorted(root.glob("*.json")):
        if path.name == PLAYBOOKS_FILE or path.name.startswith("_"):
            continue
        raw = _read_json(path)
        if not isinstance(raw, dict) or not str(raw.get("pack") or "").strip():
            continue
        pack = dict(raw)
        pack["pack"] = str(pack["pack"]).strip()
        pack["manifest_file"] = path.name
        packs.append(pack)
    return packs


def get_pack(pack_name: str) -> dict | None:
    for pack in load_packs():
        if pack["pack"] == pack_name:
            return pack
    return None


def _normalize_spec(pack: dict, raw: dict) -> dict:
    source = str(raw.get("source") or "").strip()
    spec = {
        "pack": pack["pack"],
        "pack_title": str(pack.get("title") or "").strip(),
        "doc_key": str(raw.get("doc_key") or "").strip(),
        "source": source,
        "source_path": (BASE_DIR / source) if source else None,
        "title": str(raw.get("title") or "").strip(),
        "doc_no": str(raw.get("doc_no") or "").strip(),
        "issuer": str(raw.get("issuer") or "").strip(),
        "effective_date": raw.get("effective_date"),
        "role": str(raw.get("role") or "policy").strip(),
        "version_label": str(raw.get("version_label") or pack.get("version") or "2026.1").strip(),
        "notes": str(raw.get("notes") or "").strip(),
        "required": bool(raw.get("required", True)),
        "supersedes": str(raw.get("supersedes") or "").strip(),
        "amends": str(raw.get("amends") or "").strip(),
        "derived_from": str(raw.get("derived_from") or "").strip(),
    }
    if not spec["doc_key"]:
        spec["doc_key"] = Path(source).stem if source else spec["pack"] + "_doc"
    return spec


def iter_doc_specs(include_optional: bool = True) -> list[dict]:
    specs: list[dict] = []
    for pack in load_packs():
        for raw in pack.get("documents") or []:
            spec = _normalize_spec(pack, raw)
            if not spec["required"] and not include_optional:
                continue
            specs.append(spec)
    return specs


def get_doc_spec(pack: str, doc_key: str) -> dict | None:
    for spec in iter_doc_specs():
        if spec["pack"] == pack and spec["doc_key"] == doc_key:
            return spec
    return None


def spec_available(spec: dict) -> bool:
    path = spec.get("source_path")
    return bool(path) and Path(path).is_file()


def spec_meta(spec: dict, source_hash: str = "") -> dict:
    """把清单条目转成编译器需要的 meta dict。"""
    return {
        "pack": spec["pack"],
        "title": spec["title"],
        "doc_no": spec["doc_no"],
        "issuer": spec["issuer"],
        "effective_date": spec["effective_date"],
        "source_filename": Path(spec["source"]).name if spec.get("source") else "",
        "source_hash": source_hash,
        "doc_key": spec["doc_key"],
        "role": spec["role"],
        "version_label": spec["version_label"],
        "notes": spec["notes"],
        "supersedes": spec.get("supersedes", ""),
        "amends": spec.get("amends", ""),
        "derived_from": spec.get("derived_from", ""),
    }


def load_playbooks() -> dict:
    path = packs_dir() / PLAYBOOKS_FILE
    if not path.exists():
        return {"version": "", "playbooks": []}
    raw = _read_json(path)
    if not isinstance(raw, dict):
        return {"version": "", "playbooks": []}
    playbooks = [row for row in (raw.get("playbooks") or []) if isinstance(row, dict)]
    return {
        "version": str(raw.get("version") or ""),
        "updated_at": str(raw.get("updated_at") or ""),
        "playbooks": playbooks,
    }


def playbook_list() -> list[dict]:
    return list(load_playbooks().get("playbooks") or [])


def required_sources_missing() -> list[dict]:
    """必填但缺失的来源文件（编译脚本与 check 脚本用）。"""
    missing: list[dict] = []
    for spec in iter_doc_specs():
        if spec["required"] and not spec_available(spec):
            missing.append(spec)
    return missing
