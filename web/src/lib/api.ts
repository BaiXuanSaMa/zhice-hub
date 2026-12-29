/**
 * 统一 API 客户端（契约 §5 / §6 + C2 冻结响应，2026-11-26 D2 联调）。
 *
 * - credentials: "include"（HttpOnly 会话 Cookie）；写请求自动带 X-CSRF-Token（读 csrf_token Cookie）
 * - multipart（政策上传 / 材料综述）用 FormData，浏览器自动带 boundary，不手动设 Content-Type
 * - 非 2xx 解析统一错误信封 {error:{code,message,request_id}} → ApiError
 * - 成功响应过 Zod schema 校验，形状不符抛 INTERNAL（防止脏数据进组件）
 * - 401 时广播 `sutuo:unauthorized`，由 AuthProvider 清理登录态并回登录页
 * - 默认请求真实后端；VITE_USE_MOCK=1 时走 lib/mock.ts（离线 fallback，非验收路径）
 */
import {
  academicResponseSchema,
  adminAuditResponseSchema,
  adminRunsResponseSchema,
  authUserSchema,
  chatResponseSchema,
  chatSessionsResponseSchema,
  evalSummarySchema,
  guidanceResponseSchema,
  policyDiffSchema,
  policyDocumentsResponseSchema,
  policyPublishResponseSchema,
  policySearchResponseSchema,
  policyUploadResponseSchema,
  policyVersionsResponseSchema,
  replyResponseSchema,
  reviewResponseSchema,
  studentProfileSchema,
  summarizeResponseSchema,
  sutuoResponseSchema,
  teacherOverviewSchema,
  teacherRulesResponseSchema,
  workloadResponseSchema,
  workloadRulesSchema,
} from "./schemas";
import type {
  AcademicResponse,
  AdminAuditResponse,
  AdminRunsResponse,
  AuthUser,
  ChatRequest,
  ChatResponse,
  ChatSessionsResponse,
  EvalSummary,
  FeedbackRequest,
  GuidanceResponse,
  LoginRequest,
  PolicyDiff,
  PolicyDocument,
  PolicyDocumentsResponse,
  PolicyPublishResponse,
  PolicyRollbackResponse,
  PolicySearchResponse,
  PolicyUploadResponse,
  PolicyVersion,
  PolicyVersionsResponse,
  ReplyResponse,
  ReviewResponse,
  ReviewResult,
  StudentProfileResponse,
  SummarizeResponse,
  SutuoResponse,
  TeacherOverviewResponse,
  TeacherRulesResponse,
  WorkloadResponse,
  WorkloadRules,
} from "./types";
import { ApiError, parseErrorEnvelope } from "./errors";
import { joinPath, readCookie } from "./utils";

/** 运行时校验器（Zod schema 满足）：只要求 parse(unknown) -> 任意值。 */
export interface ResponseParser {
  parse: (input: unknown) => unknown;
}

type HttpMethod = "GET" | "POST" | "PUT" | "PATCH" | "DELETE";

export interface RequestOptions {
  method?: HttpMethod;
  body?: unknown;
  query?: Record<string, string | number | boolean | null | undefined>;
  schema?: ResponseParser;
  signal?: AbortSignal;
}

const RAW_API_BASE = import.meta.env.VITE_API_BASE ?? "/api";
export const API_BASE = RAW_API_BASE.replace(/\/$/, "");

/**
 * 默认真实后端（Lead 决策 2026-11-26）：仅显式 VITE_USE_MOCK=1 时启用离线 mock。
 * `__USE_MOCK__` 由 vite.config.ts 在构建期按 env/.env 折叠为字面量（R-D2 P2）：
 * 生产默认构建为 false，mock 动态 chunk 不会产出；离线演示构建显式 VITE_USE_MOCK=1 才包含。
 */
export const USE_MOCK: boolean = __USE_MOCK__;

export const UNAUTHORIZED_EVENT = "sutuo:unauthorized";

function buildUrl(path: string, query?: RequestOptions["query"]): string {
  const url = joinPath(API_BASE, path);
  if (!query) return url;
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === null || value === undefined || value === "") continue;
    search.set(key, String(value));
  }
  const queryString = search.toString();
  return queryString ? `${url}?${queryString}` : url;
}

/** 先跑 Zod 校验（形状不符直接报错），再按契约 DTO 类型返回。 */
function parseViaSchema<T>(payload: unknown, schema: ResponseParser, path: string): T {
  try {
    schema.parse(payload);
  } catch (error) {
    const detail = error instanceof Error ? error.message : String(error);
    throw new ApiError("INTERNAL", `接口 ${path} 响应与契约不符：${detail.split("\n")[0]}`);
  }
  return payload as T;
}

function notifyUnauthorized(path: string): void {
  if (path === "/auth/login" || typeof window === "undefined") return;
  window.dispatchEvent(new CustomEvent(UNAUTHORIZED_EVENT));
}

function isFormData(value: unknown): value is FormData {
  return typeof FormData !== "undefined" && value instanceof FormData;
}

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = "GET", body, query, signal } = options;
  if (__USE_MOCK__) {
    const url = buildUrl(path, query);
    const { mockRequest } = await import("./mock"); // 仅 mock 构建保留该 chunk
    const payload = await mockRequest<T>(url, { method, body, signal });
    return options.schema ? parseViaSchema<T>(payload, options.schema, path) : payload;
  }
  return httpRequest<T>(path, options);
}

/**
 * 真实 fetch 路径（导出仅供单元测试注入 fetch stub；页面请用 `request`）。
 * - credentials: "include"；写请求自动带 X-CSRF-Token（读 csrf_token Cookie）
 * - 统一错误信封 → ApiError；401 广播 sutuo:unauthorized
 */
export async function httpRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = "GET", body, query, schema, signal } = options;
  const url = buildUrl(path, query);

  const headers: Record<string, string> = { Accept: "application/json" };
  const formData = isFormData(body);
  if (body !== undefined && !formData) headers["Content-Type"] = "application/json";
  if (method !== "GET") {
    const csrf = readCookie("csrf_token");
    if (csrf) headers["X-CSRF-Token"] = csrf;
  }

  let response: Response;
  try {
    response = await fetch(url, {
      method,
      headers,
      credentials: "include",
      body: body === undefined || body === null ? undefined : formData ? body : JSON.stringify(body),
      signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError("INTERNAL", "无法连接后端，请确认 api 服务已启动", { status: 0 });
  }

  if (response.status === 204) {
    return undefined as T;
  }

  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    if (response.status === 401) notifyUnauthorized(path);
    const envelope = parseErrorEnvelope(payload, response.status);
    if (envelope) throw envelope;
    throw new ApiError("INTERNAL", `请求失败（HTTP ${response.status}）`, { status: response.status });
  }

  return schema ? parseViaSchema<T>(payload, schema, path) : (payload as T);
}

/* ------------------------------ 认证 ------------------------------ */

export function login(body: LoginRequest): Promise<AuthUser> {
  return request("/auth/login", { method: "POST", body, schema: authUserSchema });
}

export function logout(): Promise<void> {
  return request("/auth/logout", { method: "POST" });
}

export function fetchMe(): Promise<AuthUser> {
  return request("/auth/me", { schema: authUserSchema });
}

/* ------------------------------ 聊天 ------------------------------ */

export function sendChat(body: ChatRequest): Promise<ChatResponse> {
  return request("/chat", { method: "POST", body, schema: chatResponseSchema });
}

export function fetchChatSessions(): Promise<ChatSessionsResponse> {
  return request("/chat/sessions", { schema: chatSessionsResponseSchema });
}

export function sendFeedback(body: FeedbackRequest): Promise<void> {
  return request("/feedback", { method: "POST", body });
}

/* ------------------------------ 学生端 ------------------------------ */

export function fetchStudentProfile(): Promise<StudentProfileResponse> {
  return request("/student/profile", { schema: studentProfileSchema });
}

export function fetchStudentSutuo(): Promise<SutuoResponse> {
  return request("/student/sutuo", { schema: sutuoResponseSchema });
}

export function fetchStudentAcademic(): Promise<AcademicResponse> {
  return request("/student/academic", { schema: academicResponseSchema });
}

/* ------------------------------ 教师端 ------------------------------ */

export function fetchTeacherOverview(): Promise<TeacherOverviewResponse> {
  return request("/teacher/overview", { schema: teacherOverviewSchema });
}

export interface WorkloadQuery {
  year?: number;
  category?: string;
  teacher_id?: string;
}

export function fetchTeacherWorkload(query: WorkloadQuery = {}): Promise<WorkloadResponse> {
  return request("/teacher/workload", {
    query: { year: query.year, category: query.category, teacher_id: query.teacher_id },
    schema: workloadResponseSchema,
  });
}

export function fetchWorkloadRules(): Promise<WorkloadRules> {
  return request("/teacher/workload/rules", { schema: workloadRulesSchema });
}

/** 材料初审：POST /api/teacher/review（body {rows, headers?}）。 */
export function fetchTeacherReview(rows: Record<string, unknown>[], headers?: string[]): Promise<ReviewResponse> {
  return request("/teacher/review", {
    method: "POST",
    body: { rows, headers: headers ?? null },
    schema: reviewResponseSchema,
  });
}

/** 退回话术：POST /api/teacher/replies（body {batch, reviewer?, only_failed}）。 */
export function fetchTeacherReplies(
  batch: Record<string, unknown>,
  onlyFailed = true,
): Promise<ReplyResponse> {
  return request("/teacher/replies", {
    method: "POST",
    body: { batch, only_failed: onlyFailed },
    schema: replyResponseSchema,
  });
}

/** 多文件综述：multipart（files + title）；无文件时传 JSON {title}。 */
export function fetchTeacherSummarize(title: string, files: File[] = []): Promise<SummarizeResponse> {
  if (files.length > 0) {
    const form = new FormData();
    form.append("title", title);
    for (const file of files) form.append("files", file);
    return request("/teacher/summarize", { method: "POST", body: form, schema: summarizeResponseSchema });
  }
  return request("/teacher/summarize", {
    method: "POST",
    body: { title },
    schema: summarizeResponseSchema,
  });
}

export function fetchTeacherRules(query = ""): Promise<TeacherRulesResponse> {
  return request("/teacher/rules", { query: { query }, schema: teacherRulesResponseSchema });
}

export function fetchTeacherGuidance(task = ""): Promise<GuidanceResponse> {
  return request("/policy/guidance", { query: { task }, schema: guidanceResponseSchema });
}

/** 下载工作量 CSV：GET /api/teacher/workload/export.csv（带会话 Cookie）。 */
export async function downloadWorkloadCsv(query: WorkloadQuery = {}): Promise<string> {
  const filename = `workload_${query.teacher_id ?? "self"}_${query.year ?? "current"}.csv`;
  if (__USE_MOCK__) {
    const { mockWorkloadCsv } = await import("./mock");
    triggerDownload(mockWorkloadCsv(), filename);
    return filename;
  }
  const response = await fetch(buildUrl("/teacher/workload/export.csv", {
    year: query.year,
    category: query.category,
    teacher_id: query.teacher_id,
  }), { credentials: "include" });
  if (!response.ok) {
    if (response.status === 401) notifyUnauthorized("/teacher/workload/export.csv");
    throw new ApiError("INTERNAL", `导出失败（HTTP ${response.status}）`, { status: response.status });
  }
  const disposition = response.headers.get("content-disposition") ?? "";
  const matched = /filename="?([^";]+)"?/.exec(disposition);
  const suggested = matched?.[1] ?? filename;
  triggerDownload(await response.blob(), suggested);
  return suggested;
}

function triggerDownload(content: Blob | string, filename: string): void {
  if (typeof document === "undefined") return;
  const blob = typeof content === "string" ? new Blob([content], { type: "text/csv;charset=utf-8" }) : content;
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  // 立刻 revoke 在部分浏览器会让下载拿到空 blob；延后释放，确保下载已开始。
  if (typeof window !== "undefined") {
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}

/* ------------------------------ 政策 / 管理端 ------------------------------ */

export async function fetchPolicyDocuments(): Promise<PolicyDocumentsResponse> {
  return request("/policy/documents", { schema: policyDocumentsResponseSchema });
}

export async function fetchPolicyVersions(documentId: number): Promise<PolicyVersionsResponse> {
  return request(`/policy/documents/${documentId}/versions`, { schema: policyVersionsResponseSchema });
}

export function fetchPolicyDiff(versionId: number): Promise<PolicyDiff> {
  return request(`/policy/versions/${versionId}/diff`, { schema: policyDiffSchema });
}

export function publishPolicyVersion(versionId: number): Promise<PolicyPublishResponse> {
  return request(`/policy/versions/${versionId}/publish`, {
    method: "POST",
    schema: policyPublishResponseSchema,
  });
}

export function rollbackPolicyDocument(
  documentId: number,
  targetVersionId: number,
): Promise<PolicyRollbackResponse> {
  return request(`/policy/documents/${documentId}/rollback`, {
    method: "POST",
    body: { target_version_id: targetVersionId },
    schema: policyPublishResponseSchema,
  });
}

export function searchPolicy(keyword: string, version = "published"): Promise<PolicySearchResponse> {
  return request("/policy/search", {
    query: { q: keyword, version },
    schema: policySearchResponseSchema,
  });
}

export interface PolicyUploadInput {
  file: File;
  pack: string;
  title: string;
  doc_no?: string;
  issuer?: string;
  effective_date?: string;
  create_new?: boolean;
}

export function uploadPolicyDocument(input: PolicyUploadInput): Promise<PolicyUploadResponse> {
  const form = new FormData();
  form.append("file", input.file);
  form.append("pack", input.pack);
  form.append("title", input.title);
  if (input.doc_no) form.append("doc_no", input.doc_no);
  if (input.issuer) form.append("issuer", input.issuer);
  if (input.effective_date) form.append("effective_date", input.effective_date);
  if (input.create_new) form.append("create_new", "1");
  return request("/policy/documents", { method: "POST", body: form, schema: policyUploadResponseSchema });
}

export interface PolicyVersionUploadInput {
  documentId: number;
  file: File;
  version_label?: string;
  notes?: string;
}

export function uploadPolicyVersion(input: PolicyVersionUploadInput): Promise<PolicyUploadResponse> {
  const form = new FormData();
  form.append("file", input.file);
  if (input.version_label) form.append("version_label", input.version_label);
  if (input.notes) form.append("notes", input.notes);
  return request(`/policy/documents/${input.documentId}/versions`, {
    method: "POST",
    body: form,
    schema: policyUploadResponseSchema,
  });
}

export function fetchEvalSummary(): Promise<EvalSummary> {
  return request("/admin/eval/summary", { schema: evalSummarySchema });
}

export function fetchAdminRuns(limit = 50): Promise<AdminRunsResponse> {
  return request("/admin/runs", { query: { limit }, schema: adminRunsResponseSchema });
}

export function fetchAdminAudit(limit = 50): Promise<AdminAuditResponse> {
  return request("/admin/audit", { query: { limit }, schema: adminAuditResponseSchema });
}

export type { ReviewResult };
export type { PolicyDocument, PolicyVersion };