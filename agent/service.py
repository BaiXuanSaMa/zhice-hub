# -*- coding: utf-8 -*-
"""对外服务入口：前端 / FastAPI 只调用 ask() 与 ask_stream()，不关心内部图结构。

职责（契约 §4.2 + §10 CR-07/CR-08）：
1. 组装状态、调用智能体图；
2. 每次 ask 都写 agent_runs（成功/失败都写；失败把 error 记进 plan/verify）；
3. 工具调用写 tool_audit（数字/引用的可追溯证据）；
4. ask_stream 按 SSE 语义 yield 标准事件：meta→trace*→token*→citations→verify→done；
   error 可在任意点出现并终止；SSE 心跳 : ping 与传输头/鉴权由 API 层负责（B2 不重复发 ping）。
5. role=anonymous（CR-08）：不落 student_id/teacher_id/历史，agent_runs.user_id=None；
   chat_sessions/chat_messages 由 API 层负责持久化，本层不写。

返回统一结构在旧字段基础上新增：run_id / request_id / verify（契约 §4.2、CR-07）。
"""
from __future__ import annotations

import threading
import time
import uuid

from agent.graph import run
from data_access import repository as repo

ANONYMOUS_ROLE = "anonymous"
TOKEN_CHUNK_SIZE = 48
# CR-07：SSE 心跳默认 15 秒（作为标准 ping 事件发出；API 传输层可再映射成 ": ping" 注释）
STREAM_PING_SECONDS = 15.0


def new_session_id() -> str:
    return uuid.uuid4().hex[:12]


def new_request_id() -> str:
    return uuid.uuid4().hex[:16]


def _user_id(role: str, student_id: str, teacher_id: str) -> str | None:
    """agent_runs.user_id（dbfix 已加列）：匿名写 NULL，登录用户先落业务 id。

    教师/学生账号的 users.id 由 C2 在认证层维护；agent 层拿不到时用业务 id，
    语义上仍可回溯到唯一用户，且不泄漏密码/会话信息。
    """
    if role == ANONYMOUS_ROLE:
        return None
    if role in ("teacher", "admin"):
        return teacher_id or None
    return student_id or None


def _empty_verify() -> dict:
    return {
        "pass": True,
        "problems": [],
        "notes": [],
        "unsupported_numbers": [],
        "unsupported_citations": [],
    }


def _empty_result(session_id: str, run_id: str) -> dict:
    return {
        "answer": "请输入你的问题。",
        "intent": "smalltalk",
        "intent_label": "闲聊 / 引导",
        "confidence": 0.0,
        "citations": [],
        "tool_name": "",
        "tool_result": {},
        "trace": [],
        "reflect": {"pass": True, "problems": [], "notes": []},
        "verify": _empty_verify(),
        "used_llm": False,
        "suggested": [],
        "session_id": session_id,
        "run_id": run_id,
        "request_id": run_id,
        "error": "",
    }


def _write_agent_run(*, run_id: str, session_id: str, query: str, result: dict,
                     role: str, student_id: str, teacher_id: str,
                     latency_ms: int, error: str) -> None:
    """写 agent_runs；DB 异常不能影响对话（可观测性优先但不阻断业务）。"""
    tool_result = result.get("tool_result") or {}
    tool_name = str(result.get("tool_name") or "")
    tool_args = result.get("tool_args") or {}
    rag = result.get("rag") or {}
    verify = result.get("verify") or {}
    plan = {
        "role": role,
        "route_reason": (result.get("trace") or [{}])[0].get("detail", ""),
        "error": error or "",
    }
    run_record = {
        "id": run_id,
        "request_id": run_id,
        "session_id": session_id,
        "query": query,
        "intent": result.get("intent") or ("internal_error" if error else None),
        "plan": plan,
        "tool_calls": [{
            "name": tool_name,
            "args": tool_args if isinstance(tool_args, dict) else {},
            "ok": bool(tool_result.get("ok")),
            "error": str(tool_result.get("error") or (error or ""))[:300],
        }] if tool_name else [],
        "retrieval": {
            "found": bool(rag.get("found")),
            "hit_count": len(rag.get("hits") or []),
            "citation_count": len(result.get("citations") or []),
            "verify_pass": bool(verify.get("pass")),
        },
        "citations": result.get("citations") or [],
        "verify": verify,
        "latency_ms": int(latency_ms),
        "used_llm": bool(result.get("used_llm")),
        # CR-08：匿名不落 user_id；数据库加列前该字段会被 repository 忽略
        "user_id": _user_id(role, student_id, teacher_id),
    }
    try:
        repo.save_agent_run(run_record)
    except Exception:  # noqa: BLE001 - 审计失败不影响对话
        pass


def _log_tool_call(session_id: str, actor_id: str, result: dict) -> None:
    tool_name = result.get("tool_name") or ""
    if not tool_name:
        return
    tool_result = result.get("tool_result") or {}
    try:
        repo.log_tool_call(
            session_id,
            actor_id,
            tool_name,
            result.get("tool_args") or {},
            {
                "ok": bool(tool_result.get("ok", True)),
                "intent": result.get("intent"),
                "credits": (tool_result.get("data") or {}).get("credits")
                if isinstance(tool_result.get("data"), dict) else None,
                "verify_pass": (result.get("verify") or {}).get("pass"),
            },
        )
    except Exception:  # noqa: BLE001 - 审计失败不影响对话
        pass


def ask(
    query: str,
    student_id: str = "",
    student_name: str = "",
    history: list[dict] | None = None,
    session_id: str | None = None,
    teacher_id: str = "",
    role: str = "student",
    scope: str = "",
    college: str = "",
    *,
    request_id: str | None = None,
) -> dict:
    """问一句，返回 {answer, intent, citations, tool_result, trace, verify, run_id, ...}。

    scope / college 只由 API 层从登录态注入，用于工具层做数据范围判定（越权防护）。
    默认空串保持向后兼容：老调用方不传时，工具层按"非全校范围"处理（更严格，不会放权）。
    """
    started = time.perf_counter()
    query = (query or "").strip()
    session_id = session_id or new_session_id()
    run_id = (request_id or new_request_id()).strip() or new_request_id()
    role = (role or "student").strip().lower()

    # CR-08：匿名不携带任何个人身份/历史/范围，避免个人数据经上下文泄漏
    if role == ANONYMOUS_ROLE:
        student_id, student_name, teacher_id, history = "", "", "", []
        scope, college = "", ""
    else:
        history = history or []

    if not query:
        result = _empty_result(session_id, run_id)
        _write_agent_run(
            run_id=run_id, session_id=session_id, query=query, result=result, role=role,
            student_id=student_id, teacher_id=teacher_id,
            latency_ms=int((time.perf_counter() - started) * 1000), error="",
        )
        return result

    error = ""
    try:
        out = run({
            "query": query,
            "student_id": student_id or "",
            "student_name": student_name or "",
            "teacher_id": teacher_id or "",
            "role": role,
            "scope": scope or "",
            "college": college or "",
            "run_id": run_id,
            "history": history or [],
            "session_id": session_id,
        })
    except Exception as exc:  # noqa: BLE001 - 单轮异常不应把前端整页打挂
        error = (type(exc).__name__ + ": " + str(exc))[:300]
        out = {
            "answer": "服务暂时不可用，请稍后重试；制度类问题仍可用离线规则回答。",
            "intent": "internal_error",
            "intent_label": "内部错误",
            "confidence": 0.0,
            "citations": [],
            "tool_name": "",
            "tool_result": {},
            "trace": [{"node": "运行异常", "detail": error, "ts": round(time.time(), 3)}],
            "reflect": {"pass": False, "problems": [error], "notes": []},
            "verify": {
                "pass": False, "problems": ["运行异常：" + error], "notes": [],
                "unsupported_numbers": [], "unsupported_citations": [],
            },
            "used_llm": False,
            "suggested": [],
        }

    latency_ms = int((time.perf_counter() - started) * 1000)
    result = {
        "answer": out.get("answer", ""),
        "intent": out.get("intent", ""),
        "intent_label": out.get("intent_label", ""),
        "confidence": out.get("confidence", 0.0),
        "citations": out.get("citations") or [],
        "tool_name": out.get("tool_name") or "",
        "tool_result": out.get("tool_result") or {},
        "tool_args": out.get("tool_args") or {},
        "rag": out.get("rag") or {},
        "trace": out.get("trace") or [],
        "reflect": out.get("reflect") or {"pass": True, "problems": [], "notes": []},
        "verify": out.get("verify") or _empty_verify(),
        "used_llm": bool(out.get("used_llm")),
        "suggested": out.get("suggested") or [],
        "session_id": session_id,
        "run_id": run_id,
        "request_id": run_id,
        "error": error,
    }

    _log_tool_call(session_id, student_id or teacher_id or "", result)
    _write_agent_run(
        run_id=run_id, session_id=session_id, query=query, result=result, role=role,
        student_id=student_id, teacher_id=teacher_id, latency_ms=latency_ms, error=error,
    )
    return result


def _token_chunks(text: str, size: int = TOKEN_CHUNK_SIZE) -> list[str]:
    """把答案切成流式 token 片段；拼接后与 answer 完全一致。"""
    text = text or ""
    return [text[index:index + size] for index in range(0, len(text), size)] or [""]


def ask_stream(*args, **kwargs):
    """按 SSE 语义 yield 事件（契约 §10 CR-07）。

    顺序固定：meta → trace* → token* → citations → verify → done；
    error 可在任意点出现并终止（之后不再 yield done）。
    心跳：默认每 STREAM_PING_SECONDS（15s）发一个标准 ping 事件；API 层可把它写成
    ": ping" 注释，也可以传 ping_seconds=0 完全交给传输层（避免双心跳）。
    响应头（Cache-Control/X-Accel-Buffering）、鉴权与限流由 FastAPI 层负责。
    """
    request_id = str(kwargs.pop("request_id", "") or "").strip() or new_request_id()
    ping_seconds = kwargs.pop("ping_seconds", STREAM_PING_SECONDS)
    try:
        ping_seconds = float(ping_seconds or 0)
    except (TypeError, ValueError):
        ping_seconds = STREAM_PING_SECONDS

    holder: dict = {}

    def _worker() -> None:
        try:
            holder["result"] = ask(*args, request_id=request_id, **kwargs)
        except BaseException as exc:  # noqa: BLE001 - 统一转成 error 事件
            holder["error"] = exc

    if ping_seconds > 0:
        thread = threading.Thread(target=_worker, daemon=True)
        thread.start()
        last_ping = time.monotonic()
        while thread.is_alive():
            thread.join(min(0.2, ping_seconds))
            now = time.monotonic()
            if now - last_ping >= ping_seconds:
                yield {"event": "ping", "data": {}}
                last_ping = now
    else:
        _worker()

    if "error" in holder:
        exc = holder["error"]
        yield {
            "event": "error",
            "data": {"code": "INTERNAL", "message": str(exc)[:300], "request_id": request_id},
        }
        return
    result = holder.get("result") or {}

    yield {
        "event": "meta",
        "data": {
            "request_id": request_id,
            "run_id": result.get("run_id") or request_id,
            "session_id": result.get("session_id"),
            "intent": result.get("intent") or "",
            "intent_label": result.get("intent_label") or "",
        },
    }
    for item in result.get("trace") or []:
        if not isinstance(item, dict):
            continue
        yield {
            "event": "trace",
            "data": {
                "node": str(item.get("node") or ""),
                "detail": str(item.get("detail") or ""),
                "ts": item.get("ts"),
            },
        }
    for chunk in _token_chunks(str(result.get("answer") or "")):
        yield {"event": "token", "data": {"text": chunk}}
    yield {"event": "citations", "data": {"items": result.get("citations") or []}}
    yield {"event": "verify", "data": result.get("verify") or _empty_verify()}
    yield {
        "event": "done",
        "data": {
            "answer": result.get("answer") or "",
            "tool_result": result.get("tool_result") or {},
            "suggested": result.get("suggested") or [],
            "used_llm": bool(result.get("used_llm")),
            "reflect": result.get("reflect") or {"pass": True, "problems": [], "notes": []},
        },
    }
