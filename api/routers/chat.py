# -*- coding: utf-8 -*-
"""对话端点：/api/chat、/api/chat/stream、sessions、feedback（契约 §5.2 + CR-07/CR-08）。"""
from __future__ import annotations

import logging
import uuid
from typing import Any, Iterator

from fastapi import APIRouter, Request, Response
from fastapi.responses import StreamingResponse

from api import config, metrics, rate_limit, sse
from api.deps import CurrentUser, OptionalUser, audit_forbidden, client_ip
from api.errors import ApiError
from api.schemas import ChatRequest, FeedbackRequest
from data_access import repository as repo

log = logging.getLogger("campus_api.chat")
router = APIRouter(prefix="/api", tags=["chat"])

# CR-08：匿名可用意图白名单（个人数据类意图返回 200 登录提示）
ANONYMOUS_INTENTS = frozenset({
    "sutuo_calc", "sutuo_rules", "sutuo_diff", "process_guide",
    "course_rules", "handbook_qa", "policy_guidance",
})
LOGIN_HINT_ANSWER = (
    "请先登录后再查询个人数据。登录后可以通过学号/工号进入学生端或教师端，"
    "系统会结合你的成绩、素拓记录与教师工作量数据回答；未登录也可以继续问制度与办事流程。"
)


def _load_service():
    from agent import service

    return service


def _new_session_id() -> str:
    service = _load_service()
    factory = getattr(service, "new_session_id", None)
    if callable(factory):
        try:
            return str(factory())
        except Exception:  # noqa: BLE001
            pass
    return uuid.uuid4().hex[:12]


def _anonymous_intent(query: str) -> str:
    try:
        from agent.router import rule_classify

        return str(rule_classify(query).get("intent") or "")
    except Exception:  # noqa: BLE001 - 路由失败时不放行个人数据
        return ""


def _anonymous_allowed(query: str) -> bool:
    return _anonymous_intent(query) in ANONYMOUS_INTENTS


def _enforce_anonymous_rate(request: Request) -> None:
    key = "anonymous:" + (client_ip(request) or "unknown")
    if not rate_limit.hit(key, config.anonymous_rate_limit(), config.anonymous_rate_window_seconds()):
        raise ApiError(429, "RATE_LIMITED", "匿名提问过于频繁，请稍后再试或登录使用")


def _empty_verify() -> dict:
    return {"pass": True, "problems": [], "notes": [],
            "unsupported_numbers": [], "unsupported_citations": []}


def _empty_reflect() -> dict:
    return {"pass": True, "problems": []}


def _login_hint_response(body: ChatRequest, request_id: str) -> dict:
    intent = _anonymous_intent(body.message) or "handbook_qa"
    return {
        "run_id": uuid.uuid4().hex,
        "session_id": body.session_id or "",
        "request_id": request_id,
        "answer": LOGIN_HINT_ANSWER,
        "intent": intent,
        "intent_label": "需要登录",
        "confidence": 0.0,
        "citations": [],
        "trace": [],
        "verify": _empty_verify(),
        "reflect": _empty_reflect(),
        "used_llm": False,
        "suggested": ["登录后查看我的素拓学分", "登录后查看我的学业进度"],
        "tool_name": "",
        "tool_result": {},
    }


def _session_history(user, requested_session_id: str | None) -> tuple[str, list[dict]]:
    """取会话历史；返回 (session_id, history)。会校验会话归属（IDOR）。"""
    session_id = (requested_session_id or "").strip() or _new_session_id()
    existing = repo.get_chat_session(session_id)
    # 严格 owner 校验：NULL owner 的旧会话不再对任意登录用户开放（C2 安全修复）。
    if existing is not None and existing.get("user_id") != user.user_id:
        raise ApiError(403, "FORBIDDEN", "无权访问该会话")
    history: list[dict] = []
    if existing is not None:
        messages = repo.get_chat_messages(session_id, limit=config.max_history_messages())
        history = [{"role": item["role"], "content": item["content"]} for item in messages]
    else:
        repo.upsert_chat_session({
            "id": session_id,
            "user_id": user.user_id,
            "role_context": user.role,
        })
    return session_id, history


def _ask_kwargs(user, message: str, session_id: str | None, history: list[dict]) -> dict:
    """组装 agent.service.ask 的入参。

    role / scope / college 必须一起从**登录态**带上：
    工具层要判定"这个用户能不能查那位教师的工作量"，只靠 role 不够
    （admin 与 scope=全校的教师都算全校范围），而这两项只有认证层知道。
    这些值全部来自服务端已验签的会话，前端传什么都不影响。
    """
    if user is None or user.is_anonymous:
        return {
            "query": message,
            "student_id": "",
            "student_name": "",
            "history": [],
            "session_id": None,
            "teacher_id": "",
            "role": "anonymous",
            "scope": "",
            "college": "",
        }
    return {
        "query": message,
        "student_id": user.student_id or "",
        "student_name": user.display_name if user.student_id else "",
        "history": history,
        "session_id": session_id,
        "teacher_id": user.teacher_id or "",
        "role": user.role,
        "scope": user.scope or "",
        "college": user.college or "",
    }


def _build_chat_response(result: dict, request_id: str, session_id: str | None) -> dict:
    run_id = str(result.get("run_id") or result.get("request_id") or uuid.uuid4().hex)
    return {
        "run_id": run_id,
        "session_id": str(result.get("session_id") or session_id or ""),
        "request_id": str(result.get("request_id") or request_id),
        "answer": str(result.get("answer") or ""),
        "intent": str(result.get("intent") or ""),
        "intent_label": str(result.get("intent_label") or ""),
        "confidence": float(result.get("confidence") or 0.0),
        "citations": list(result.get("citations") or []),
        "trace": list(result.get("trace") or []),
        "verify": dict(result.get("verify") or _empty_verify()),
        "reflect": dict(result.get("reflect") or _empty_reflect()),
        "used_llm": bool(result.get("used_llm")),
        "suggested": list(result.get("suggested") or []),
        "tool_name": str(result.get("tool_name") or ""),
        "tool_result": dict(result.get("tool_result") or {}),
    }


def _persist_message(session_id: str, role: str, content: str, meta: dict) -> None:
    try:
        repo.add_chat_message({"session_id": session_id, "role": role, "content": content, "meta": meta})
    except Exception:  # noqa: BLE001 - 会话持久化失败不影响回答
        log.warning("会话消息持久化失败 session=%s role=%s", session_id, role, exc_info=True)


@router.post("/chat")
def chat(body: ChatRequest, request: Request, user: OptionalUser) -> dict:
    request_id = getattr(request.state, "request_id", "") or uuid.uuid4().hex
    anonymous = user is None or user.is_anonymous
    if anonymous:
        _enforce_anonymous_rate(request)
        if not _anonymous_allowed(body.message):
            metrics.CHAT_REQUESTS.labels(mode="sync", role="anonymous", result="login_hint").inc()
            return _login_hint_response(body, request_id)

    session_id: str | None = None
    history: list[dict] = []
    if not anonymous:
        session_id, history = _session_history(user, body.session_id)
        _persist_message(session_id, "user", body.message, {"request_id": request_id})

    kwargs = _ask_kwargs(user, body.message, session_id, history)
    result = sse.call_ask(kwargs)
    response = _build_chat_response(result, request_id, session_id)
    if anonymous:
        response["session_id"] = ""  # CR-08：匿名不落会话

    if not anonymous and session_id:
        _persist_message(session_id, "assistant", response["answer"], {
            "run_id": response["run_id"],
            "intent": response["intent"],
            "citations": response["citations"],
            "verify": response["verify"],
        })
    metrics.CHAT_REQUESTS.labels(
        mode="sync", role=(user.role if user else "anonymous"), result="ok"
    ).inc()
    return response


def _login_hint_events(request_id: str) -> Iterator[dict]:
    yield {"event": "meta", "data": {
        "request_id": request_id,
        "run_id": request_id,
        "session_id": "",
        "intent": "auth_required",
        "intent_label": "需要登录",
    }}
    yield {"event": "done", "data": {
        "answer": LOGIN_HINT_ANSWER,
        "tool_result": {},
        "suggested": ["登录后查看我的素拓学分"],
        "used_llm": False,
        "reflect": _empty_reflect(),
    }}


@router.post("/chat/stream")
def chat_stream(body: ChatRequest, request: Request, user: OptionalUser) -> StreamingResponse:
    request_id = getattr(request.state, "request_id", "") or uuid.uuid4().hex
    anonymous = user is None or user.is_anonymous
    if anonymous:
        _enforce_anonymous_rate(request)
        if not _anonymous_allowed(body.message):
            metrics.SSE_STREAMS.labels(result="login_hint").inc()
            return StreamingResponse(
                sse.sse_stream(lambda: _login_hint_events(request_id), request_id),
                media_type="text/event-stream",
                headers=sse.SSE_HEADERS,
            )

    session_id: str | None = None
    history: list[dict] = []
    if not anonymous:
        session_id, history = _session_history(user, body.session_id)
        _persist_message(session_id, "user", body.message, {"request_id": request_id})

    kwargs = _ask_kwargs(user, body.message, session_id, history)
    # CR-07 心跳由 API 传输层负责（sse.sse_stream 的 15s `: ping`）；
    # B2 的 ask_stream 默认也会发标准 ping 事件，这里传 0 关闭，避免双心跳。
    kwargs["ping_seconds"] = 0
    collected: dict[str, Any] = {}

    def event_source() -> Iterator[dict]:
        for event in sse.service_events(kwargs, request_id, session_id):
            if isinstance(event, dict):
                name = str(event.get("event") or "")
                if name == "meta" and "meta" not in collected:
                    meta_data = dict(event.get("data") or {})
                    if anonymous:
                        meta_data["session_id"] = ""
                    collected["meta"] = meta_data
                    event = {"event": "meta", "data": meta_data}
                elif name == "done":
                    collected["done"] = event.get("data") or {}
            yield event
        # 正常结束才落库（客户端断开时生成器不会被继续执行）
        done = collected.get("done") or {}
        if not anonymous and session_id and done.get("answer"):
            _persist_message(session_id, "assistant", str(done.get("answer")), {
                "run_id": str((collected.get("meta") or {}).get("run_id") or ""),
                "intent": str((collected.get("meta") or {}).get("intent") or ""),
                "reflect": done.get("reflect") or {},
            })

    metrics.SSE_STREAMS.labels(result="ok").inc()
    return StreamingResponse(
        sse.sse_stream(event_source, request_id),
        media_type="text/event-stream",
        headers=sse.SSE_HEADERS,
    )


def _session_title(session_id: str) -> str:
    try:
        for message in repo.get_chat_messages(session_id, limit=6):
            if message.get("role") == "user" and str(message.get("content") or "").strip():
                text = str(message["content"]).strip().replace("\n", " ")
                return text[: config.session_title_max_chars()]
    except Exception:  # noqa: BLE001
        pass
    return "新对话"


@router.get("/chat/sessions")
def list_sessions(user: CurrentUser, limit: int = 50) -> dict:
    items = repo.list_chat_sessions(user_id=user.user_id, limit=min(max(limit, 1), 100))
    return {
        "items": [
            {"id": item["id"], "title": _session_title(item["id"]),
             "updated_at": item.get("updated_at")}
            for item in items
        ]
    }


@router.get("/chat/sessions/{session_id}")
def get_session(session_id: str, request: Request, user: CurrentUser) -> dict:
    session = repo.get_chat_session(session_id)
    if session is None:
        raise ApiError(404, "NOT_FOUND", "会话不存在")
    if session.get("user_id") != user.user_id:
        audit_forbidden(request, user, action="chat.session.read",
                        target=f"chat_session:{session_id}", message="无权访问该会话")
    messages = repo.get_chat_messages(session_id, limit=200)
    return {"session": session, "messages": messages}


@router.post("/feedback", status_code=204)
def feedback(body: FeedbackRequest, user: CurrentUser) -> Response:
    repo.save_feedback(body.run_id, body.rating, body.comment, user_id=user.user_id)
    return Response(status_code=204)