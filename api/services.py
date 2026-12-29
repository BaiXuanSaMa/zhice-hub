# -*- coding: utf-8 -*-
"""路由背后的领域编排：只组合已有模块（repository / teacher / tools / policy / workload / db），
不在 API 层写 SQL（policy 表 SQL 仍归 B1 PolicyStore，CR-02）。"""
from __future__ import annotations

import csv
import io
import json
import logging
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import sqlalchemy as sa

from api import config
from api.errors import ApiError
from config.settings import BASE_DIR
from data_access import repository as repo

log = logging.getLogger("campus_api.services")


def iso_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _iso(value: Any) -> Any:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return value


# ================================================================ 学生端

def student_id_of(user) -> str:
    sid = (user.student_id or "").strip()
    if not sid:
        raise ApiError(403, "FORBIDDEN", "当前账号未绑定学生身份")
    return sid


def _require_student_row(student_id: str) -> dict:
    student = repo.get_student(student_id)
    if not student:
        raise ApiError(404, "NOT_FOUND", f"未找到学号为 {student_id} 的学生")
    return student


def student_profile(student_id: str) -> dict:
    from tools import academic_tool, sutuo_tool

    student = _require_student_row(student_id)
    records = repo.get_sutuo_records(student_id)
    edu_type = student.get("edu_type", "本科")
    diagnosis = sutuo_tool.diagnose(records, edu_type)
    plan = sutuo_tool.plan_remaining(records, edu_type)
    academic = academic_tool.progress(student_id)
    return {
        "student": student,
        "sutuo": diagnosis,
        "sutuo_plan": plan,
        "academic": academic,
    }


def student_sutuo(student_id: str) -> dict:
    from tools import sutuo_tool

    _require_student_row(student_id)
    records = repo.get_sutuo_records(student_id)
    edu_type = (_require_student_row(student_id).get("edu_type") or "本科")
    return {
        "diagnosis": sutuo_tool.diagnose(records, edu_type),
        "plan": sutuo_tool.plan_remaining(records, edu_type),
    }


def student_academic(student_id: str) -> dict:
    from tools import academic_tool

    _require_student_row(student_id)
    return {"progress": academic_tool.progress(student_id)}


def import_transcript(student_id: str, filename: str, data: bytes, display_name: str = "") -> dict:
    """导入 Excel 成绩单（学生只能导入本人；CR-06 校验在路由层完成）。"""
    from data_access import providers
    from data_access.bootstrap import sync_transcript

    if not filename.lower().endswith((".xlsx", ".xlsm")):
        raise ApiError(422, "VALIDATION_ERROR", "只支持 .xlsx 成绩单")
    try:
        payload = providers.parse_excel(data)
    except providers.ProviderError as exc:
        raise ApiError(422, "VALIDATION_ERROR", str(exc)) from exc
    payload["student"] = {
        "student_id": student_id,
        "name": display_name or "Excel 导入",
    }
    try:
        return sync_transcript(payload, source="excel")
    except Exception as exc:  # noqa: BLE001 - 导入失败按校验错误返回
        raise ApiError(422, "VALIDATION_ERROR", f"成绩单导入失败：{exc}") from exc


# ================================================================ 教师端

def students_in_scope(user) -> list[dict]:
    """教师可见的学生范围（CR-06 / C2-02 fail-closed）。

    - admin 或 scope=全校：全部学生；
    - 学院教师：仅同学院学生（学生 college 为空也不放行）；
    - 教师 college 为空：返回空列表（**绝不回退到全校**）。

    性能（本轮修正）：学院教师的过滤**下推到 SQL**（select ... where college=），
    不再先把全校学生读进内存再 Python 过滤——名单一大就是几十万行对象。
    """
    from api.deps import university_wide

    if university_wide(user):
        return repo.list_students()
    if user.scope == "本人":
        return []
    college = (user.college or "").strip()
    if not college:
        return []
    return repo.list_students_in_college(college)


# 兼容旧调用名（overview 等）
_students_in_scope = students_in_scope


def teacher_overview(user) -> dict:
    """班级概况：范围学生 + 素拓记录 → 预警分级。

    性能（本轮修正）：素拓记录改成**一次批量查询**（where student_id in (...)），
    不再对学生逐个 repo.get_sutuo_records()——那是一个学生一次事务的 N+1。
    """
    from teacher import review

    students = _students_in_scope(user)
    records = repo.sutuo_records_for_students([s["student_id"] for s in students])
    return review.class_overview(students, records)


def teacher_review(rows: list[dict], headers: list[str] | None, user) -> dict:
    from teacher import review

    batch = review.check_batch(rows, headers)
    batch["reviewer"] = user.display_name or user.user_id
    batch["reviewed_at"] = iso_now()
    return {"batch": batch}


def teacher_replies(batch: dict, reviewer: str | None, only_failed: bool) -> dict:
    from teacher import review

    if not isinstance(batch, dict) or not isinstance(batch.get("results"), list):
        raise ApiError(422, "VALIDATION_ERROR", "batch 需包含 results 列表")
    items = review.reply_batch(batch, reviewer=reviewer or "", only_failed=only_failed)
    return {"items": items}


def teacher_summarize(files: list[tuple[str, bytes]], title: str) -> dict:
    from teacher import extract, summarize

    extracted = extract.extract_many(files) if files else []
    result = summarize.generate(extracted, title or "材料综述")
    shape = result.get("outline") or {}
    outline: list[str] = []
    for item in shape.get("files") or []:
        outline.append(f"{item.get('name', '')}（{item.get('ext') or '—'}，{item.get('chars', 0)} 字）")
    for item in shape.get("failed") or []:
        outline.append(f"{item.get('name', '')}：{item.get('error', '解析失败')}")
    return {
        "text": result.get("text", ""),
        "used_llm": bool(result.get("used_llm")),
        "outline": outline,
        "outline_detail": shape,
        "error": result.get("error", ""),
    }


def teacher_rules(query: str) -> dict:
    from tools import knowledge_tool, sutuo_tool

    query = (query or "").strip()
    hits = sutuo_tool.explain(query)
    explain_parts = [
        f"{hit.get('clause') or '条款'}：{hit.get('text', '')}" for hit in hits[:6]
    ]
    if not explain_parts and query:
        found = knowledge_tool.search(query)
        for citation in (found.get("citations") or [])[:4]:
            explain_parts.append(
                f"{citation.get('source', '')} · {citation.get('heading') or '正文'}："
                f"{citation.get('snippet', '')}"
            )
    catalog = [
        {
            "clause": item.get("clause", ""),
            "title": item.get("name", ""),
            "summary": item.get("note") or item.get("proof") or item.get("module_name", ""),
        }
        for item in sutuo_tool.catalog()
    ]
    return {
        "explain": "\n\n".join(explain_parts) or "未检索到相关条款，请换个关键词再试。",
        "catalog": catalog,
        "hits": hits,
    }


def workload_query(teacher_id: str, year: int, category: str | None = None,
                   include_excluded: bool = True) -> dict:
    from tools import workload_tool

    return workload_tool.query_teacher(
        teacher_id, year, category=category or None,
        include_excluded=include_excluded,
    )


def workload_rules() -> dict:
    from tools import workload_tool

    return workload_tool.rules()


def workload_simulate(payload: dict) -> dict:
    from tools import workload_tool

    advisors = []
    for item in payload.get("advisors") or []:
        advisor = dict(item) if isinstance(item, dict) else {"teacher_id": str(item)}
        advisor.pop("is_first", None) if advisor.get("is_first") is None else None
        advisors.append(advisor)
    project = {
        key: value for key, value in payload.items()
        if key not in ("advisors",) and value is not None
    }
    project.setdefault("result_status", "awarded")
    return workload_tool.simulate({"project": project, "advisors": advisors})


WORKLOAD_CSV_COLUMNS = [
    "project_id", "title", "category", "subcategory", "competition_type",
    "level", "award", "base_points", "share", "points", "eligible",
    "excluded_reason", "table_id", "clause", "special_type", "team_level", "service_years",
]


def workload_csv(teacher_id: str, year: int, category: str | None = None) -> tuple[str, bytes]:
    result = workload_query(teacher_id, year, category=category)
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=WORKLOAD_CSV_COLUMNS, extrasaction="ignore")
    writer.writeheader()
    for row in result.get("rows") or []:
        clean = {key: row.get(key, "") for key in WORKLOAD_CSV_COLUMNS}
        clean["eligible"] = "1" if row.get("eligible") else "0"
        for key, value in clean.items():
            if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
                clean[key] = "'" + value
        writer.writerow(clean)
    data = ("\ufeff" + buffer.getvalue()).encode("utf-8")
    return f"workload_{teacher_id}_{year}.csv", data


# ================================================================ 政策平台

_STORE = None


def get_store():
    """PolicyStore 单例（policy 表 SQL 由 B1 独占，API 只调用其方法）。"""
    global _STORE
    if _STORE is None:
        from policy.store import PolicyStore

        _STORE = PolicyStore()
    return _STORE


def map_policy_error(exc: Exception) -> ApiError:
    """policy 层异常 → 统一错误信封。"""
    from policy.models import PolicyParseError
    from policy.store import PolicyStoreError

    if isinstance(exc, PolicyParseError):
        return ApiError(422, "POLICY_PARSE_ERROR", str(exc) or "政策解析失败",
                        {"problems": list(getattr(exc, "problems", []) or [])})
    if isinstance(exc, PolicyStoreError):
        status = int(getattr(exc, "http_status", 500) or 500)
        code = str(getattr(exc, "code", "INTERNAL") or "INTERNAL")
        return ApiError(status, code, str(exc), getattr(exc, "detail", None))
    return ApiError(500, "INTERNAL", f"政策服务异常：{exc}")


def policy_documents() -> dict:
    store = get_store()
    items = store.list_documents()
    return {"items": items, "total": len(items)}


def policy_versions(document_id: int) -> dict:
    store = get_store()
    if store.get_document(document_id) is None:
        raise ApiError(404, "NOT_FOUND", f"政策文档不存在：{document_id}")
    items = store.list_versions(document_id)
    return {"items": items, "total": len(items)}


def policy_version(version_id: int) -> dict:
    store = get_store()
    version = store.get_version(version_id)
    if version is None:
        raise ApiError(404, "NOT_FOUND", f"政策版本不存在：{version_id}")
    return version


def policy_diff(version_id: int) -> dict:
    """版本与其上一版本的条款/表格差异（首个版本对比空文档）。"""
    from policy.diff import diff_versions

    store = get_store()
    version = store.get_version(version_id)
    if version is None:
        raise ApiError(404, "NOT_FOUND", f"政策版本不存在：{version_id}")
    document_id = int(version["document_id"])
    versions = store.list_versions(document_id)
    ids = [int(item["id"]) for item in versions]
    previous_id = ids[ids.index(version_id) + 1] if version_id in ids and ids.index(version_id) + 1 < len(ids) else None
    new_compiled = store.compiled_document(version_id)
    if new_compiled is None:
        raise ApiError(404, "NOT_FOUND", "版本条款不存在")
    old_compiled = store.compiled_document(previous_id) if previous_id else None
    old_payload = old_compiled.to_dict() if old_compiled is not None else {
        "meta": new_compiled.meta.to_dict(), "clauses": [], "tables": [], "relations": [], "warnings": [],
    }
    diff = diff_versions(old_payload, new_compiled)
    return diff.to_dict() if hasattr(diff, "to_dict") else dict(diff)


def policy_ingest(filename: str, data: bytes, meta: dict, created_by: str,
                  create_new: bool = False) -> dict:
    """上传/导入政策文件（CR-04）：返回 {document_id, version_id, diff, warnings, ...}。"""
    from policy.ingest import ingest_upload

    try:
        result = ingest_upload(get_store(), filename, data, meta,
                               created_by=created_by, create_new=create_new)
    except Exception as exc:  # noqa: BLE001 - 统一映射为错误信封
        raise map_policy_error(exc) from exc
    return {
        "document_id": result.get("document_id"),
        "version_id": result.get("version_id"),
        "diff": result.get("diff") if isinstance(result.get("diff"), dict) else getattr(result.get("diff"), "to_dict", lambda: {})(),
        "warnings": list(result.get("warnings") or []),
        "status": result.get("status", "draft"),
        "created_document": bool(result.get("created_document")),
    }


def policy_publish(version_id: int, actor: str) -> dict:
    store = get_store()
    try:
        result = store.publish(version_id, actor=actor)
    except Exception as exc:  # noqa: BLE001
        raise map_policy_error(exc) from exc
    if isinstance(result, dict) and result.get("ok") is False:
        code = str(result.get("error") or "VALIDATION_ERROR")
        status = 422 if code in ("POLICY_PARSE_ERROR", "VALIDATION_ERROR") else 409
        raise ApiError(status, code, "发布被拒绝", {
            "problems": result.get("problems") or [],
            "warnings": result.get("warnings") or [],
        })
    return result if isinstance(result, dict) else {}


def policy_rollback(document_id: int, target_version_id: int, actor: str) -> dict:
    store = get_store()
    try:
        result = store.rollback_document(document_id, target_version_id, actor=actor)
    except Exception as exc:  # noqa: BLE001
        raise map_policy_error(exc) from exc
    if isinstance(result, dict) and result.get("ok") is False:
        code = str(result.get("error") or "VALIDATION_ERROR")
        status = 422 if code in ("POLICY_PARSE_ERROR", "VALIDATION_ERROR") else 409
        raise ApiError(status, code, "回滚被拒绝", {"problems": result.get("problems") or []})
    return result if isinstance(result, dict) else {}


def _version_ids_for(version_param: str) -> list[int]:
    """CR-04 检索版本语义：published（默认）/ archived / all / <version_id>。"""
    store = get_store()
    documents = store.list_documents()
    if str(version_param).isdigit():
        return [int(version_param)]
    ids: list[int] = []
    for document in documents:
        if version_param in ("published", ""):
            if document.get("current_version_id"):
                ids.append(int(document["current_version_id"]))
        elif version_param == "all":
            ids.extend(int(item["id"]) for item in store.list_versions(document["id"]))
        elif version_param == "archived":
            ids.extend(
                int(item["id"]) for item in store.list_versions(document["id"])
                if item.get("status") == "archived"
            )
    return ids


def policy_search(query: str, version_param: str = "published", top_k: int = 5) -> dict:
    from policy.retrieval import search_documents

    store = get_store()
    snapshots: list[dict] = []
    for version_id in _version_ids_for(version_param):
        compiled = store.compiled_document(version_id)
        if compiled is None:
            continue
        payload = compiled.to_dict()
        payload["version_id"] = version_id
        payload["pack"] = compiled.meta.pack
        payload["doc_key"] = compiled.meta.doc_key
        snapshots.append(payload)
    hits = search_documents(snapshots, query, top_k=top_k) if snapshots else []
    citations = [
        {
            "source": hit.get("source", ""),
            "heading": hit.get("heading_path") or hit.get("heading", ""),
            "clause": hit.get("clause", ""),
            "score": hit.get("score", 0.0),
            "snippet": hit.get("snippet", ""),
        }
        for hit in hits[:8]
    ]
    return {"hits": hits, "citations": citations, "version": version_param}


def policy_guidance(task: str) -> dict:
    from policy.guidance import generate_guidance

    try:
        guidance = generate_guidance(task)
    except Exception as exc:  # noqa: BLE001 - 检索索引异常按内部错误返回
        raise ApiError(500, "INTERNAL", f"工作指引生成失败：{exc}") from exc
    return {
        "playbook_id": guidance.get("playbook_id", ""),
        "title": guidance.get("title", ""),
        "audience": guidance.get("audience", ""),
        "deadline": guidance.get("deadline"),
        "steps": list(guidance.get("steps") or []),
        "risks": list(guidance.get("risks") or []),
        "citations": list(guidance.get("citations") or []),
        "matched_keywords": list(guidance.get("matched_keywords") or []),
        "warnings": list(guidance.get("warnings") or []),
    }


# ================================================================ 管理端

def eval_summary() -> dict:
    reports_dir = BASE_DIR / "eval" / "reports"
    report: dict = {}
    try:
        files = sorted(reports_dir.glob("*.json"), key=lambda path: path.stat().st_mtime)
        if files:
            report = json.loads(files[-1].read_text(encoding="utf-8"))
    except (OSError, ValueError):
        report = {}
    rates = report.get("rates") or {}
    counts = report.get("counts") or {}
    retrieval = {
        "intent_accuracy": rates.get("intent"),
        "item_accuracy": rates.get("item"),
        "credits_accuracy": rates.get("credits"),
        "citation_accuracy": rates.get("cite"),
        "samples": len(report.get("results") or []),
    }
    answers = {
        "correct": (counts.get("intent") or [0, 0])[0] if isinstance(counts.get("intent"), list) else 0,
        "total": (counts.get("intent") or [0, 0])[1] if isinstance(counts.get("intent"), list) else 0,
    }
    runs = repo.recent_agent_runs(200)
    latencies = [int(item.get("latency_ms") or 0) for item in runs]
    latencies = [value for value in latencies if value > 0]
    costs = [float(item.get("cost") or 0) for item in runs]
    latency = {
        "count": len(latencies),
        "avg_ms": round(sum(latencies) / len(latencies), 1) if latencies else 0.0,
        "p95_ms": _percentile(latencies, 0.95),
    }
    cost = {
        "total": round(sum(costs), 4),
        "avg": round(sum(costs) / len(costs), 6) if costs else 0.0,
        "tokens": sum(int(item.get("tokens") or 0) for item in runs),
        "used_llm": sum(1 for item in runs if item.get("used_llm")),
    }
    workload = _workload_eval_stats()
    return {
        "retrieval": retrieval,
        "answers": answers,
        "workload": workload,
        "latency": latency,
        "cost": cost,
        "generated_at": iso_now(),
        "report_file": str(reports_dir),
    }


def _percentile(values: list[int], ratio: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round((len(ordered) - 1) * ratio))))
    return float(ordered[index])


def _workload_eval_stats() -> dict:
    try:
        from tools import workload_tool

        rules = workload_tool.rules()
        return {
            "tables": len(rules.get("tables") or {}),
            "categories": len(rules.get("categories") or {}),
            "special_rules": len(rules.get("special_rules") or {}),
            "version": (rules.get("meta") or {}).get("version", ""),
        }
    except Exception:  # noqa: BLE001 - 评测汇总不因规则缺失 500
        return {}


def recent_agent_runs(limit: int = 50) -> dict:
    return {"items": repo.recent_agent_runs(limit)}


def recent_audit(limit: int = 50) -> dict:
    return {"items": repo.recent_audit_log(limit)}


# ================================================================ 健康检查

def db_status() -> dict:
    """数据库探针：**只回状态与方言**，不回连接串、不回异常原文。

    原实现把 engine.url（即使 hide_password，也带着主机名/端口/库名/用户名）和
    str(exc)（SQLAlchemy 的异常里常含完整 DSN 与驱动栈）直接放进 /readyz 响应，
    而 /readyz 是不需要登录的公开端点——等于把内网拓扑送给任何扫描器。
    错误细节走 log.exception，只留在服务端日志里。
    """
    from db.session import get_engine

    try:
        engine = get_engine()
        with engine.connect() as conn:
            conn.execute(sa.text("SELECT 1"))
        return {"ok": True, "dialect": engine.dialect.name}
    except Exception:  # noqa: BLE001 - readyz 用状态表达，不抛
        log.exception("readyz: 数据库探针失败")
        return {"ok": False, "error": "数据库不可用"}


# db.health.vector_status 的 error 文案会带上底层异常（Postgres 的异常里含 DSN、
# 主机名、库名），公开端点不能原样透出，只保留"有没有问题"这个布尔信息。
_VECTOR_PUBLIC_KEYS = ("enabled", "dim", "ready")


def vector_status() -> dict:
    """向量能力探针：对外只回 enabled/dim/ready 三个字段。

    detail 一律本地记录：/readyz 谁都能打（负载均衡、外部扫描器），
    错误原文属于服务端排障信息，不属于任何匿名调用方。
    """
    from db.health import vector_status as _vector_status

    try:
        raw = _vector_status()
    except Exception:  # noqa: BLE001
        log.exception("readyz: 向量探针失败")
        return {"enabled": False, "dim": 0, "ready": False}
    status = {key: raw.get(key) for key in _VECTOR_PUBLIC_KEYS}
    if raw.get("error"):
        log.warning("readyz: 向量未就绪（原文不外传）：%s", raw.get("error"))
    return status
