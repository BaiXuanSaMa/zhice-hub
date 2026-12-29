# -*- coding: utf-8 -*-
"""智能体状态：LangGraph 各节点共享的数据结构。

都是普通字段（没有用 add_messages 归约器），节点只需返回"要更新的键"。
"""
from __future__ import annotations

from typing import Any, TypedDict


class AgentState(TypedDict, total=False):
    # 输入
    query: str                      # 本轮用户问题
    history: list[dict]             # 最近几轮对话 [{"role","content"}]
    student_id: str                 # 当前登录学号（可为空）
    student_name: str
    teacher_id: str                 # 当前登录教师工号（教师/管理员，可为空）
    role: str                       # student / teacher / admin / anonymous（契约 §10 CR-08）
    # 数据范围与学院：工具层做越权判定必须拿到它们，否则只能靠 role 猜（P0 越权根因）。
    # 只由 api/routers/chat.py 从登录态注入，绝不接受前端/模型传入的值。
    scope: str                      # 教师数据范围：全校 / 学院 / 本人 / ""
    college: str                    # 教师所属学院（数据范围收敛用）
    run_id: str                     # 本次运行 id（= request_id，写 agent_runs 与 SSE meta 用）

    # 路由结果
    intent: str                     # 意图 key
    intent_label: str               # 意图中文名
    confidence: float
    need_student: bool              # 该意图是否需要学生登录
    need_teacher: bool              # 该意图是否需要教师身份（工作量汇总类）
    route_reason: str

    # 工具 / 检索结果
    tool_name: str
    tool_args: dict
    tool_result: dict
    rag: dict                       # knowledge_tool.search 的返回

    # 算分过程的元信息：命中的条目、来源、候选、缺失槽位（前端"判断依据"要用）
    calc_meta: dict
    needs_clarify: bool             # 需要用户确认条目/补参数时，跳过模型改写

    # 输出
    answer: str
    citations: list[dict]
    reflect: dict                   # 反思校验结论
    verify: dict                    # 逐句校验（policy.verify.verify_answer 结构，契约 §3.3）
    trace: list[dict]               # 每个节点的执行痕迹（前端展示"真的跑了"）
    used_llm: bool
    suggested: list[str]            # 推荐追问
    error: str
    meta: dict[str, Any]
