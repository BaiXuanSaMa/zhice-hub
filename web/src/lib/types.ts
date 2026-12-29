/**
 * 前端类型：与 C2 真实 API 响应逐字段对齐（2026-11-26 D2 联调实测）。
 *
 * 来源优先级：api/schemas.py（Pydantic 响应模型）> api/services.py / routers（dict 组装）
 *             > docs/v2_contracts.md §5.3 / §10。
 * 说明：
 * - 契约只冻结了部分端点的顶层键（如 WorkloadResponse / GuidanceResponse / EvalSummary 的子 dict），
 *   子结构按真实响应补全；D1 的「假设」字段已按实测替换（student/profile、teacher/overview 等）。
 * - 列表端点一律 `{items, total}`；错误信封 `{error:{code,message,request_id}}`（N-06）。
 * - 时间统一 ISO-8601 UTC 字符串，展示层本地化（N-05）。
 */

/* ------------------------------- 通用 / 认证 ------------------------------- */

export type Role = "student" | "teacher" | "admin";

export interface LoginRequest {
  role: Role;
  username: string;
  password: string;
}

export interface AuthUser {
  user_id: string;
  role: Role;
  display_name: string;
  college: string | null;
  scope: string;
  student_id: string | null;
  teacher_id: string | null;
}

export interface ApiErrorEnvelope {
  error: {
    code: string;
    message: string;
    request_id: string;
  };
}

/* ------------------------------- 聊天 / SSE ------------------------------- */

export interface ChatRequest {
  message: string;
  session_id: string | null;
}

export interface Citation {
  source: string;
  heading?: string | null;
  clause?: string | null;
  score?: number | null;
  snippet?: string | null;
  [extra: string]: unknown;
}

export interface TraceStep {
  node: string;
  detail: string;
  ts?: number;
}

export interface ReflectResult {
  pass: boolean;
  problems: string[];
  notes?: string[];
}

export interface VerifyResult {
  pass: boolean;
  problems: string[];
  notes: string[];
  unsupported_numbers: string[];
  unsupported_citations: number[];
  intent?: string;
  checked_numbers?: string[];
  enforced?: boolean;
  advisory_problems?: string[];
}

export interface ChatResponse {
  run_id: string;
  session_id: string;
  request_id: string;
  answer: string;
  intent: string;
  intent_label: string;
  confidence: number;
  citations: Citation[];
  trace: TraceStep[];
  verify: VerifyResult;
  reflect: ReflectResult;
  used_llm: boolean;
  suggested: string[];
  tool_name: string;
  tool_result: Record<string, unknown>;
}

export interface ChatSessionSummary {
  id: string;
  title: string;
  updated_at: string | null;
}

export interface ChatSessionsResponse {
  items: ChatSessionSummary[];
}

export interface FeedbackRequest {
  run_id: string;
  rating: number;
  comment?: string;
}

export type SSEEventName = "meta" | "trace" | "token" | "citations" | "verify" | "done" | "error";

export interface SSEMetaData {
  request_id: string;
  run_id: string;
  session_id: string;
  intent: string;
  intent_label: string;
}

export interface SSETraceData {
  node: string;
  detail: string;
  ts?: number;
}

export interface SSETokenData {
  text: string;
}

export interface SSECitationsData {
  items: Citation[];
}

export type SSEVerifyData = VerifyResult;

export interface SSEDoneData {
  answer: string;
  tool_result: Record<string, unknown>;
  suggested: string[];
  used_llm: boolean;
  reflect: ReflectResult;
}

export interface SSEErrorData {
  code: string;
  message: string;
  request_id: string;
}

export type ChatStreamEvent =
  | { event: "meta"; data: SSEMetaData }
  | { event: "trace"; data: SSETraceData }
  | { event: "token"; data: SSETokenData }
  | { event: "citations"; data: SSECitationsData }
  | { event: "verify"; data: SSEVerifyData }
  | { event: "done"; data: SSEDoneData }
  | { event: "error"; data: SSEErrorData };

/* ------------------------------- 学生端 ------------------------------- */

export type RiskLevel = "ok" | "watch" | "risk";

export interface StudentInfo {
  student_id: string;
  name: string;
  college: string;
  major: string | null;
  grade: number | null;
  edu_type: string;
  completed_semesters: number;
  total_credits: number;
  failed_courses: number;
  updated_at: string;
}

/** 素拓诊断（tools/sutuo_tool.diagnose）。 */
export interface SutuoModule {
  module: string;
  name: string;
  earned: number;
  required: number | null;
  suggested: number;
  count: number;
  gap: number;
  passed: boolean;
}

export interface SutuoDiagnosis {
  edu_type: string;
  total_required: number;
  total_earned: number;
  total_gap: number;
  modules: SutuoModule[];
  strict_ok: boolean;
  balanced: boolean;
  cross_ok: boolean;
  verdict: string;
  clause_refs: string[];
  version: string;
}

export interface SutuoPlanOption {
  item_id: string;
  name: string;
  params: Record<string, unknown>;
  credits_each: number;
  times: number;
  subtotal: number;
  clause: string;
}

export interface SutuoPlanEntry {
  module: string;
  module_name: string;
  gap: number;
  options: SutuoPlanOption[];
}

export interface SutuoPlan {
  plan: SutuoPlanEntry[];
  note: string;
}

export interface StudentProfileResponse {
  student: StudentInfo;
  sutuo: SutuoDiagnosis;
  sutuo_plan: SutuoPlan;
  academic: AcademicProgress;
}

export interface SutuoResponse {
  diagnosis: SutuoDiagnosis;
  plan: SutuoPlan;
}

export interface AcademicStudent {
  student_id: string;
  name: string;
  college: string;
  major: string | null;
  grade: number | null;
  completed_semesters: number;
}

export interface AcademicCurriculum {
  total_credits: number;
  modules_verified: boolean;
  source: string;
  note: string;
}

export interface AcademicCredits {
  passed: number;
  required: number;
  remaining: number;
  failed_count: number;
  course_count: number;
}

export interface AcademicModule {
  module: string;
  name: string;
  earned: number;
  reference: number;
  /** 模块未核实（verified=false）时为 null：不是 0，不要当成"已补齐"渲染。 */
  gap: number | null;
  verified: boolean;
}

export interface ChecklistItem {
  item: string;
  ok: boolean;
  detail: string;
  source: string;
}

export interface AcademicProgress {
  found: boolean;
  student: AcademicStudent;
  curriculum: AcademicCurriculum;
  credits: AcademicCredits;
  failed_courses: string[];
  modules: AcademicModule[];
  sutuo: SutuoDiagnosis;
  sutuo_plan: SutuoPlan;
  checklist: ChecklistItem[];
  ready: boolean;
}

export interface AcademicResponse {
  progress: AcademicProgress;
}

/* ------------------------------- 教师端 ------------------------------- */

export interface TeacherOverviewRow {
  student_id: string;
  name: string;
  major: string | null;
  grade: number | null;
  edu_type: string;
  sutuo_earned: number;
  sutuo_required: number;
  sutuo_gap: number;
  failed_courses: number;
  total_credits: number;
  level: RiskLevel;
  label: string;
  verdict: string;
}

export interface TeacherOverviewResponse {
  rows: TeacherOverviewRow[];
  counts: Record<string, number>;
  total: number;
  avg_earned: number;
  need_attention: TeacherOverviewRow[];
}

export type WorkloadCategory = "high_breakthrough" | "high_excellent" | "general";

export type CompetitionType =
  | "top_competition"
  | "challenge_cup_special"
  | "high_discipline"
  | "arts_sports"
  | "dachuang"
  | "social_practice"
  | "student_org"
  | "general_discipline"
  | "school_dachuang";

export type ExcludedReason =
  | "duplicate_work"
  | "first_advisor_cap"
  | "invalid_share"
  | "not_awarded"
  | "table_missing";

export interface WorkloadRow {
  project_id: number | string;
  title: string;
  category: WorkloadCategory;
  subcategory: string | null;
  competition_type: CompetitionType | null;
  level: string | null;
  award: string | null;
  base_points: number | null;
  share: number | null;
  points: number | null;
  eligible: boolean;
  excluded_reason: ExcludedReason | null;
  table_id: string | null;
  clause: string;
  special_type?: "social_practice_team" | "student_org" | null;
  team_level?: string | null;
  service_years?: number | null;
}

export interface WorkloadLimits {
  first_advisor_min_share: number;
  first_advisor_max_projects_per_type: number;
  point_value_cny: number;
  high_quality_cap_ratio: number;
  round_decimals?: number;
  cap_applies_to?: CompetitionType[];
  same_work_same_year_highest_only?: boolean;
  high_quality_cap_note?: string;
  [extra: string]: unknown;
}

export interface WorkloadResponse {
  teacher_id: string;
  year: number;
  total: number;
  high_quality_total: number;
  general_total: number;
  counts: Record<string, number>;
  rows: WorkloadRow[];
  limits: WorkloadLimits;
}

export interface WorkloadTableRow {
  level?: string;
  award?: string;
  points?: number;
  [extra: string]: unknown;
}

export interface WorkloadTableDef {
  caption: string;
  clause?: string;
  headers?: string[];
  levels?: string[];
  rows: WorkloadTableRow[];
  [extra: string]: unknown;
}

export interface WorkloadRules {
  meta: {
    title: string;
    doc_no: string;
    issuer?: string;
    effective_from: string;
    version: string;
    source_url?: string;
    [extra: string]: unknown;
  };
  tables: Record<string, WorkloadTableDef>;
  special_rules?: Record<string, Record<string, unknown>>;
  categories?: Record<string, { tables?: string[]; competition_types?: string[]; [k: string]: unknown }>;
  rules: {
    first_advisor_min_share: number;
    first_advisor_max_projects_per_type: number;
    point_value_cny: number;
    high_quality_cap_ratio: number;
    round_decimals?: number;
    [extra: string]: unknown;
  };
  competition_types?: Record<string, string>;
  [extra: string]: unknown;
}

export type ReviewVerdict = "pass" | "warn" | "reject";

export interface ReviewCandidate {
  item_id: string;
  name: string;
  score: number;
}

export interface ReviewResult {
  student_id: string;
  name: string;
  item_text: string;
  item_id: string;
  module: string;
  declared: number | null;
  credits: number | null;
  legacy_credits: number | null;
  verdict: ReviewVerdict;
  reasons: string[];
  clause: string;
  detail: string;
  proof: string;
  match_score: number;
  candidates: ReviewCandidate[];
}

export interface ReviewBatch {
  results: ReviewResult[];
  counts: Record<ReviewVerdict, number> & Record<string, number>;
  total: number;
  duplicates: Array<Record<string, unknown>>;
  declared_sum: number;
  calc_sum: number;
  diff_sum: number;
  pass_rate: number;
  reviewer: string;
  reviewed_at: string;
}

export interface ReviewResponse {
  batch: ReviewBatch;
}

export interface ReplyItem {
  student_id: string;
  name: string;
  item: string;
  verdict: string;
  text: string;
}

export interface ReplyResponse {
  items: ReplyItem[];
}

export interface SummarizeFileOutline {
  name: string;
  ext: string;
  chars: number;
  keywords?: string[];
  [extra: string]: unknown;
}

export interface SummarizeResponse {
  text: string;
  used_llm: boolean;
  outline: string[];
  outline_detail?: {
    files?: SummarizeFileOutline[];
    failed?: Array<Record<string, unknown>>;
    overall_keywords?: string[];
    total_chars?: number;
    [extra: string]: unknown;
  };
  error?: string;
}

export interface TeacherRuleCard {
  clause: string;
  title: string;
  summary: string;
}

export interface TeacherRulesResponse {
  explain: string;
  catalog: TeacherRuleCard[];
  hits: Array<Record<string, unknown>>;
}

/* ------------------------------- 政策 / 管理端 ------------------------------- */

export type PolicyStatus = "draft" | "published" | "archived";

export interface PolicyDocument {
  id: number;
  document_id?: number;
  pack: string;
  title: string;
  doc_no: string | null;
  issuer: string | null;
  effective_date: string | null;
  status: PolicyStatus;
  current_version_id: number | null;
  created_at: string;
  current_version_label?: string;
  version_count?: number;
}

export interface PolicyVersion {
  id: number;
  version_id?: number;
  document_id: number;
  version_label: string;
  source_filename: string | null;
  source_hash: string | null;
  page_count: number | null;
  parsed_at: string | null;
  published_at: string | null;
  status: PolicyStatus;
  parser_version: string | null;
  created_by: string | null;
  notes: string;
  meta?: Record<string, unknown>;
  warnings?: string[];
  clause_count?: number;
  table_count?: number;
  document?: Record<string, unknown>;
}

export interface PolicyDiffChanged {
  clause_key: string;
  old: string;
  new: string;
  fields?: string[];
  old_heading_path?: string;
  new_heading_path?: string;
  numeric_changes: Array<Record<string, unknown>>;
}

export interface PolicyRuleHint {
  pack: string;
  file: string;
  note: string;
}

export interface PolicyDiff {
  added: string[];
  removed: string[];
  changed: PolicyDiffChanged[];
  moved?: Array<Record<string, unknown>>;
  table_changes: Array<Record<string, unknown>>;
  affected_packs: string[];
  rule_hints?: PolicyRuleHint[];
  summary?: Record<string, number>;
}

export interface PolicySearchHit {
  chunk_id: string;
  clause_key: string;
  source: string;
  title: string;
  heading?: string;
  heading_path: string | null;
  clause: string | null;
  text: string;
  snippet: string;
  score: number;
  doc_role: string | null;
  item_hint?: string | string[] | null;
  page: number | null;
  version_id: number | null;
  [extra: string]: unknown;
}

export interface PolicySearchResponse {
  hits: PolicySearchHit[];
  citations: Citation[];
  version?: string;
}

export interface PolicyUploadResponse {
  document_id: number;
  version_id: number;
  diff: PolicyDiff;
  warnings: string[];
  status: PolicyStatus;
  created_document: boolean;
}

export interface PolicyPublishResponse {
  ok: boolean;
  document_id: number;
  version_id: number;
  current_version_id: number | null;
  archived_version_ids?: number[];
  affected_packs?: string[];
  rule_hints?: PolicyRuleHint[];
  index_version?: number;
}

export interface PolicyRollbackResponse extends PolicyPublishResponse {
  already_current?: boolean;
}

export interface PolicyDocumentsResponse {
  items: PolicyDocument[];
  total: number;
}

export interface PolicyVersionsResponse {
  items: PolicyVersion[];
  total: number;
}

export interface EvalSummary {
  retrieval: Record<string, number | null>;
  answers: Record<string, number>;
  workload: Record<string, number | string>;
  latency: Record<string, number>;
  cost: Record<string, number>;
  generated_at: string;
  report_file?: string;
}

export interface AgentRunRow {
  id: string;
  session_id: string | null;
  user_id: string | null;
  request_id: string;
  query: string;
  intent: string | null;
  plan?: Record<string, unknown>;
  tool_calls?: Array<Record<string, unknown>>;
  retrieval?: Record<string, unknown>;
  answer?: string | null;
  citations?: Citation[];
  verify?: VerifyResult;
  latency_ms: number | null;
  tokens: number;
  cost: number;
  used_llm: boolean;
  created_at: string;
}

export interface AuditLogRow {
  id: number;
  actor_id: string | null;
  action: string;
  target: string | null;
  detail?: Record<string, unknown>;
  ip: string | null;
  created_at: string;
}

export interface AdminRunsResponse {
  items: AgentRunRow[];
}

export interface AdminAuditResponse {
  items: AuditLogRow[];
}

/* ------------------------------- 工作指引 ------------------------------- */

export interface GuidanceStep {
  title: string;
  detail: string;
  deadline: string | null;
  materials: string[];
  clause_refs: string[];
  tool: string | null;
}

export interface GuidanceResponse {
  playbook_id: string;
  title: string;
  audience: string;
  deadline: string | null;
  steps: GuidanceStep[];
  risks: string[];
  citations: Citation[];
  matched_keywords?: string[];
  warnings?: string[];
}
