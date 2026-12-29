/**
 * 离线 mock 层（仅 VITE_USE_MOCK=1）：D2 起只是离线 fallback；
 * 默认与验收路径都直连真实后端。行为尽量贴近 C2 真实语义：
 * - /me 未登录返回 401 信封；角色不符返回 403；写请求（mock 内）不校验 CSRF（真实由后端校验）
 * - 列表 {items,total}；匿名 chat 个人意图返回 200 登录提示、session_id=""
 * - SSE 顺序 meta → trace → token → citations → verify → done；「触发错误」时先 meta/trace 再发 error（终止不补 done）
 */
import { ApiError } from "./errors";
import {
  ACADEMIC_RESPONSE,
  ADMIN_AUDIT,
  ADMIN_RUNS,
  CHAT_ANSWERS,
  DEMO_USERS,
  EVAL_SUMMARY,
  GUIDANCE_LIBRARY,
  POLICY_DIFF,
  POLICY_DOCUMENTS,
  POLICY_SEARCH_CITATIONS,
  POLICY_VERSIONS,
  REPLY_ITEMS,
  REVIEW_BATCH,
  STUDENT_PROFILE,
  SUGGESTED_QUESTIONS,
  SUMMARIZE_RESULT,
  SUTUO_RESPONSE,
  TEACHER_OVERVIEW,
  TEACHER_RULES,
  WORKLOAD_RESPONSE,
  WORKLOAD_RULES,
} from "./mock-data";
import type {
  ChatResponse,
  ChatStreamEvent,
  Citation,
  Role,
  SSEMetaData,
} from "./types";
import { sleep } from "./utils";

export const MOCK_STREAM_ERROR_HINT = "触发错误";

interface MockInit {
  method?: string;
  body?: unknown;
  signal?: AbortSignal;
}

interface RouteContext {
  path: string;
  params: string[];
  query: URLSearchParams;
  body: unknown;
}

type MockHandler = (ctx: RouteContext) => unknown;

const routes: { method: string; pattern: RegExp; handler: MockHandler }[] = [];
function route(method: string, pattern: RegExp, handler: MockHandler): void {
  routes.push({ method, pattern, handler });
}

/* ------------------------------ 内存状态 ------------------------------ */

interface MockState {
  user: (typeof DEMO_USERS)[Role] | null;
  documents: typeof POLICY_DOCUMENTS;
  versions: typeof POLICY_VERSIONS;
}

const state: MockState = {
  user: null,
  documents: POLICY_DOCUMENTS.map((doc) => ({ ...doc })),
  versions: POLICY_VERSIONS.map((version) => ({ ...version })),
};

function requireUser(): (typeof DEMO_USERS)[Role] {
  if (!state.user) throw new ApiError("AUTH_REQUIRED", "请先登录", { status: 401 });
  return state.user;
}

function requireRole(allowed: Role[]): (typeof DEMO_USERS)[Role] {
  const user = requireUser();
  if (!allowed.includes(user.role)) {
    throw new ApiError("FORBIDDEN", "无权访问该资源", { status: 403 });
  }
  return user;
}

function requestId(): string {
  return `req-mock-${Math.random().toString(16).slice(2, 10)}`;
}

function isAnonymousPersonal(message: string): boolean {
  return /^我|我的|我(还差|能|该|应该)|帮我查/.test(message.trim());
}

/* ------------------------------ 聊天 ------------------------------ */

function citationsFor(intent: string): Citation[] {
  if (intent === "sutuo_rules") {
    return [
      { source: "01_素拓学分认定测试办法.md", heading: "附件2 计分表", clause: "第十一条", score: 0.9, snippet: "素拓学分最迟于毕业前一个学期期末前修满。" },
      { source: "08_素拓申报材料清单与审核要点.md", heading: "审核要点", clause: "附件1", score: 0.84, snippet: "申报须提供获奖证书与成员名单。" },
    ];
  }
  return [
    { source: "01_素拓学分认定测试办法.md", heading: "附件2 计分表", clause: "附件1 表2", score: 1.0, snippet: "省级 · 第二顺位奖 1.5 学分。" },
  ];
}

function pickIntent(message: string): string {
  if (/流程|材料|认定|怎么组织|指引/.test(message)) return "sutuo_rules";
  return "sutuo_calc";
}

export function buildChatResponse(message: string, sessionId: string | null, anonymous = false): ChatResponse {
  const intent = pickIntent(message);
  const requested = requestId();
  if (anonymous && isAnonymousPersonal(message)) {
    return {
      run_id: requested, session_id: "", request_id: requested,
      answer: "请先登录后再查询个人数据。登录后可以通过学号/工号进入学生端或教师端；未登录也可以继续问制度与办事流程。",
      intent: "auth_required", intent_label: "需要登录", confidence: 0,
      citations: [], trace: [],
      verify: { pass: true, problems: [], notes: [], unsupported_numbers: [], unsupported_citations: [] },
      reflect: { pass: true, problems: [] }, used_llm: false,
      suggested: ["登录后查看我的素拓学分", "登录后查看我的学业进度"],
      tool_name: "", tool_result: {},
    };
  }
  return {
    run_id: requested,
    session_id: anonymous ? "" : sessionId ?? "sess-mock-0001",
    request_id: requested,
    answer: CHAT_ANSWERS[intent] ?? CHAT_ANSWERS.sutuo_calc!,
    intent,
    intent_label: intent === "sutuo_rules" ? "素拓办法解读" : "素拓单项学分计算",
    confidence: 0.85,
    citations: citationsFor(intent),
    trace: [
      { node: "意图路由", detail: `→ ${intent}，置信度 0.85；命中规则特征` },
      { node: "工具调用", detail: "调用 sutuo_calc → 省级 · 第二顺位奖 1.5 学分" },
      { node: "生成回答", detail: "离线模板渲染（数字与引用均来自工具/检索）" },
      { node: "反思校验", detail: "通过" },
    ],
    verify: {
      pass: true, problems: [], notes: [], unsupported_numbers: [], unsupported_citations: [],
      checked_numbers: ["1.5"], intent, enforced: false, advisory_problems: [],
    },
    reflect: { pass: true, problems: [] },
    used_llm: false,
    suggested: SUGGESTED_QUESTIONS[intent] ?? SUGGESTED_QUESTIONS.sutuo_calc!,
    tool_name: "sutuo_calc",
    tool_result: { ok: true, tool: "sutuo_calc", data: { credits: 1.5, clause: "附件1 表2" } },
  };
}

export async function* mockChatStream(
  message: string,
  options: { anonymous?: boolean; signal?: AbortSignal } = {},
): AsyncGenerator<ChatStreamEvent> {
  const { anonymous = false, signal } = options;
  const response = buildChatResponse(message, null, anonymous);
  const meta: SSEMetaData = {
    request_id: response.request_id, run_id: response.run_id, session_id: response.session_id,
    intent: response.intent, intent_label: response.intent_label,
  };
  yield { event: "meta", data: meta };
  await sleep(120, signal);

  if (response.intent === "auth_required") {
    yield {
      event: "done",
      data: { answer: response.answer, tool_result: {}, suggested: response.suggested, used_llm: false, reflect: response.reflect },
    };
    return;
  }

  if (message.includes(MOCK_STREAM_ERROR_HINT)) {
    yield { event: "trace", data: response.trace[0]! };
    await sleep(80, signal);
    yield {
      event: "error",
      data: { code: "LLM_UNAVAILABLE", message: "演示：模型服务暂不可用，已按 CR-07 规则终止流式连接（不补 done）", request_id: response.request_id },
    };
    return;
  }

  for (const step of response.trace) {
    yield { event: "trace", data: step };
    await sleep(70, signal);
  }
  for (const chunk of splitAnswer(response.answer)) {
    yield { event: "token", data: { text: chunk } };
    await sleep(14, signal);
  }
  await sleep(60, signal);
  yield { event: "citations", data: { items: response.citations } };
  await sleep(70, signal);
  yield { event: "verify", data: response.verify };
  await sleep(70, signal);
  yield {
    event: "done",
    data: { answer: response.answer, tool_result: response.tool_result, suggested: response.suggested, used_llm: false, reflect: response.reflect },
  };
}

function splitAnswer(answer: string): string[] {
  const chunks: string[] = [];
  let index = 0;
  let step = 4;
  while (index < answer.length) {
    chunks.push(answer.slice(index, index + step));
    index += step;
    step = step === 4 ? 6 : 4;
  }
  return chunks;
}

/* ------------------------------ 路由表 ------------------------------ */

route("POST", /^\/api\/auth\/login$/, ({ body }) => {
  const payload = (body ?? {}) as { role?: Role; username?: string; password?: string };
  const role = payload.role ?? "student";
  if (!payload.username || !payload.password) throw new ApiError("VALIDATION_ERROR", "请输入账号和密码", { status: 422 });
  if (payload.password !== "demo123") throw new ApiError("AUTH_REQUIRED", "用户名或密码错误", { status: 401 });
  state.user = DEMO_USERS[role];
  return state.user;
});
route("POST", /^\/api\/auth\/logout$/, () => {
  state.user = null;
  return undefined;
});
route("GET", /^\/api\/auth\/me$/, () => requireUser());

route("POST", /^\/api\/chat$/, ({ body }) => {
  const payload = (body ?? {}) as { message?: string; session_id?: string | null };
  if (!payload.message?.trim()) throw new ApiError("VALIDATION_ERROR", "问题不能为空", { status: 422 });
  const anonymous = state.user === null;
  return buildChatResponse(payload.message, payload.session_id ?? null, anonymous);
});
route("GET", /^\/api\/chat\/sessions$/, () => {
  requireUser();
  return { items: [{ id: "sess-mock-0001", title: "素拓学分与竞赛计分", updated_at: "2026-11-26T14:30:00Z" }] };
});
route("POST", /^\/api\/feedback$/, () => {
  requireUser();
  return undefined;
});

route("GET", /^\/api\/student\/profile$/, () => {
  requireRole(["student"]);
  return STUDENT_PROFILE;
});
route("GET", /^\/api\/student\/sutuo$/, () => {
  requireRole(["student"]);
  return SUTUO_RESPONSE;
});
route("GET", /^\/api\/student\/academic$/, () => {
  requireRole(["student"]);
  return ACADEMIC_RESPONSE;
});

route("GET", /^\/api\/teacher\/overview$/, () => {
  requireRole(["teacher", "admin"]);
  return TEACHER_OVERVIEW;
});
route("GET", /^\/api\/teacher\/workload$/, ({ query }) => {
  const user = requireRole(["teacher", "admin"]);
  const requested = query.get("teacher_id");
  if (user.role === "teacher" && requested && requested !== user.teacher_id) {
    throw new ApiError("FORBIDDEN", "无权查看其他教师的工作量", { status: 403 });
  }
  const year = Number(query.get("year") ?? WORKLOAD_RESPONSE.year);
  const category = query.get("category");
  const rows = category ? WORKLOAD_RESPONSE.rows.filter((row) => row.category === category) : WORKLOAD_RESPONSE.rows;
  const eligible = rows.filter((row) => row.eligible);
  const total = Math.round(eligible.reduce((sum, row) => sum + (row.points ?? 0), 0) * 100) / 100;
  return {
    ...WORKLOAD_RESPONSE,
    year,
    teacher_id: requested ?? user.teacher_id ?? WORKLOAD_RESPONSE.teacher_id,
    rows,
    total: category ? total : WORKLOAD_RESPONSE.total,
    high_quality_total: category === "general" ? 0 : total,
    general_total: category === "general" ? total : 0,
    counts: { projects: rows.length, counted: eligible.length, excluded: rows.length - eligible.length },
  };
});
route("GET", /^\/api\/teacher\/workload\/rules$/, () => {
  requireRole(["teacher", "admin"]);
  return WORKLOAD_RULES;
});
route("POST", /^\/api\/teacher\/review$/, () => {
  requireRole(["teacher", "admin"]);
  return { batch: REVIEW_BATCH };
});
route("POST", /^\/api\/teacher\/replies$/, () => {
  requireRole(["teacher", "admin"]);
  return { items: REPLY_ITEMS };
});
route("POST", /^\/api\/teacher\/summarize$/, ({ body }) => {
  requireRole(["teacher", "admin"]);
  const title = body instanceof FormData ? String(body.get("title") ?? "") : "";
  return { ...SUMMARIZE_RESULT, text: title ? `## ${title}\n\n${SUMMARIZE_RESULT.text.replace(/^## .*\n\n/, "")}` : SUMMARIZE_RESULT.text };
});
route("GET", /^\/api\/teacher\/rules$/, () => {
  requireRole(["teacher", "admin"]);
  return TEACHER_RULES;
});

route("GET", /^\/api\/policy\/guidance$/, ({ query }) => {
  requireRole(["teacher", "admin"]);
  const task = query.get("task") ?? "";
  const guidance = GUIDANCE_LIBRARY[task];
  if (!guidance) throw new ApiError("NOT_FOUND", `未找到 playbook：${task}`, { status: 404 });
  return guidance;
});

route("GET", /^\/api\/policy\/documents$/, () => {
  requireRole(["teacher", "admin"]);
  return { items: state.documents, total: state.documents.length };
});
route("GET", /^\/api\/policy\/documents\/(\d+)\/versions$/, ({ params }) => {
  requireRole(["teacher", "admin"]);
  const items = state.versions.filter((version) => version.document_id === Number(params[0]));
  return { items, total: items.length };
});
route("GET", /^\/api\/policy\/versions\/(\d+)\/diff$/, () => {
  requireRole(["admin"]);
  return POLICY_DIFF;
});
route("POST", /^\/api\/policy\/versions\/(\d+)\/publish$/, ({ params }) => {
  requireRole(["admin"]);
  const versionId = Number(params[0]);
  const version = state.versions.find((item) => item.id === versionId);
  if (!version) throw new ApiError("NOT_FOUND", "政策版本不存在", { status: 404 });
  for (const item of state.versions) {
    if (item.document_id === version.document_id) item.status = item.id === versionId ? "published" : "archived";
  }
  version.published_at = new Date().toISOString();
  const document = state.documents.find((item) => item.id === version.document_id);
  if (document) {
    document.current_version_id = versionId;
    document.status = "published";
  }
  return { ok: true, document_id: version.document_id, version_id: versionId, current_version_id: versionId };
});
route("POST", /^\/api\/policy\/documents\/(\d+)\/rollback$/, ({ params, body }) => {
  requireRole(["admin"]);
  const documentId = Number(params[0]);
  const target = Number((body as { target_version_id?: number } | undefined)?.target_version_id);
  const version = state.versions.find((item) => item.id === target && item.document_id === documentId);
  if (!version) throw new ApiError("NOT_FOUND", "目标版本不存在", { status: 404 });
  for (const item of state.versions) {
    if (item.document_id === documentId) item.status = item.id === target ? "published" : "archived";
  }
  version.published_at = new Date().toISOString();
  const document = state.documents.find((item) => item.id === documentId);
  if (document) {
    document.current_version_id = target;
    document.status = "published";
  }
  return { ok: true, document_id: documentId, version_id: target, current_version_id: target };
});
route("POST", /^\/api\/policy\/documents$/, ({ body }) => {
  requireRole(["admin"]);
  const form = body instanceof FormData ? body : null;
  const title = form ? String(form.get("title") ?? "新政策文档") : "新政策文档";
  const pack = form ? String(form.get("pack") ?? "sutuo") : "sutuo";
  const documentId = state.documents.length + 1;
  const versionId = state.versions.length + 1;
  state.documents = [
    ...state.documents,
    { id: documentId, document_id: documentId, pack, title, doc_no: form ? String(form.get("doc_no") ?? "") || null : null,
      issuer: form ? String(form.get("issuer") ?? "") || null : null, effective_date: null, status: "draft",
      current_version_id: null, created_at: new Date().toISOString(), version_count: 1 },
  ];
  state.versions = [
    ...state.versions,
    { id: versionId, version_id: versionId, document_id: documentId, version_label: "2026.1", source_filename: form ? String((form.get("file") as File | null)?.name ?? "upload.md") : "upload.md",
      source_hash: "sha256:mock-upload", page_count: null, parsed_at: new Date().toISOString(), published_at: null,
      status: "draft", parser_version: "policy-compiler-2026.1", created_by: state.user?.user_id ?? "mock", notes: "",
      clause_count: 4, table_count: 0 },
  ];
  return { document_id: documentId, version_id: versionId, diff: POLICY_DIFF, warnings: [], status: "draft", created_document: true };
});
route("POST", /^\/api\/policy\/documents\/(\d+)\/versions$/, ({ params }) => {
  requireRole(["admin"]);
  const documentId = Number(params[0]);
  const versionId = state.versions.length + 1;
  state.versions = [
    ...state.versions,
    { id: versionId, version_id: versionId, document_id: documentId, version_label: "2026.2", source_filename: "upload-v2.md",
      source_hash: "sha256:mock-v2", page_count: null, parsed_at: new Date().toISOString(), published_at: null,
      status: "draft", parser_version: "policy-compiler-2026.1", created_by: state.user?.user_id ?? "mock", notes: "",
      clause_count: 4, table_count: 0 },
  ];
  return { document_id: documentId, version_id: versionId, diff: POLICY_DIFF, warnings: [], status: "draft", created_document: false };
});
route("GET", /^\/api\/policy\/search$/, ({ query }) => {
  const user = requireUser();
  const version = query.get("version") ?? "published";
  if (version !== "published" && user.role !== "admin") {
    throw new ApiError("FORBIDDEN", "非管理员只能检索已发布版本", { status: 403 });
  }
  const keyword = query.get("q") ?? "";
  return {
    hits: [
      {
        chunk_id: "sutuo:mock:第一条:1", clause_key: "sutuo:mock:第一条:1", source: "policy-sample.md",
        title: "素拓学分认定测试办法（mock）", heading: "第一条 适用范围", heading_path: "素拓学分认定测试办法 › 第一条 适用范围",
        clause: "第一条", text: `本办法适用于全日制本科学生素质拓展学分的认定与审核（检索词：${keyword}）。`,
        snippet: "本办法适用于全日制本科学生素质拓展学分的认定与审核。", score: 0.92, doc_role: "policy",
        item_hint: [], page: null, version_id: 1,
      },
    ],
    citations: POLICY_SEARCH_CITATIONS,
    version,
  };
});

route("GET", /^\/api\/admin\/eval\/summary$/, () => {
  requireRole(["admin"]);
  return EVAL_SUMMARY;
});
route("GET", /^\/api\/admin\/runs$/, () => {
  requireRole(["admin"]);
  return ADMIN_RUNS;
});
route("GET", /^\/api\/admin\/audit$/, () => {
  requireRole(["admin"]);
  return ADMIN_AUDIT;
});

/* ------------------------------ 入口 ------------------------------ */

export async function mockRequest<T>(url: string, init: MockInit = {}): Promise<T> {
  const method = (init.method ?? "GET").toUpperCase();
  const parsed = new URL(url, "http://mock.local");
  const path = parsed.pathname;

  await sleep(100 + Math.floor(Math.random() * 120), init.signal);

  for (const item of routes) {
    if (item.method !== method) continue;
    const match = item.pattern.exec(path);
    if (!match) continue;
    const result = item.handler({
      path,
      params: match.slice(1),
      query: parsed.searchParams,
      body: init.body,
    });
    return result as T;
  }

  throw new ApiError("NOT_FOUND", `mock 未实现接口：${method} ${path}`, { status: 404 });
}

/** 离线 mock 的 CSV（与真实 /export.csv 列一致）。 */
export function mockWorkloadCsv(): string {
  const header = "project_id,title,category,subcategory,competition_type,level,award,base_points,share,points,eligible,excluded_reason,table_id,clause,special_type,team_level,service_years";
  const lines = WORKLOAD_RESPONSE.rows.map((row) => [
    row.project_id, row.title, row.category, row.subcategory ?? "", row.competition_type,
    row.level ?? "", row.award ?? "", row.base_points, row.share, row.points,
    row.eligible ? 1 : 0, row.excluded_reason ?? "", row.table_id ?? "", row.clause,
    row.special_type ?? "", row.team_level ?? "", row.service_years ?? "",
  ].join(","));
  return "\ufeff" + [header, ...lines].join("\n");
}

/** 仅供测试/演示重置 mock 状态。 */
export function resetMockState(): void {
  state.user = null;
  state.documents = POLICY_DOCUMENTS.map((doc) => ({ ...doc }));
  state.versions = POLICY_VERSIONS.map((version) => ({ ...version }));
}
