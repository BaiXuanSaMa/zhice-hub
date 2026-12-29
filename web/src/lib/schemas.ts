/**
 * Zod 运行时校验（契约 §6）：真实 API 响应进入组件前必须过 schema。
 * 策略：冻结的顶层键/核心字段严格校验；后端 dict 子结构用 looseObject / record 放宽，
 * 既防止契约漂移，又不把每个内部字段都锁死（C2 可能在 dict 内加字段）。
 */
import { z } from "zod";

const roleSchema = z.enum(["student", "teacher", "admin"]);
const riskLevelSchema = z.enum(["ok", "watch", "risk"]);
const workloadCategorySchema = z.enum(["high_breakthrough", "high_excellent", "general"]);
const competitionTypeSchema = z.enum([
  "top_competition",
  "challenge_cup_special",
  "high_discipline",
  "arts_sports",
  "dachuang",
  "social_practice",
  "student_org",
  "general_discipline",
  "school_dachuang",
]);
const policyStatusSchema = z.enum(["draft", "published", "archived"]);

/* ------------------------------- 通用 / 聊天 ------------------------------- */

export const authUserSchema = z.object({
  user_id: z.string(),
  role: roleSchema,
  display_name: z.string(),
  college: z.string().nullable(),
  scope: z.string(),
  student_id: z.string().nullable(),
  teacher_id: z.string().nullable(),
});

export const citationSchema = z.looseObject({ source: z.string() });

export const traceStepSchema = z.looseObject({ node: z.string(), detail: z.string() });

export const reflectSchema = z.looseObject({ pass: z.boolean(), problems: z.array(z.string()) });

export const verifySchema = z.looseObject({
  pass: z.boolean(),
  problems: z.array(z.string()),
  notes: z.array(z.string()),
  unsupported_numbers: z.array(z.string()),
  unsupported_citations: z.array(z.number()),
});

export const chatResponseSchema = z.looseObject({
  run_id: z.string(),
  session_id: z.string(),
  request_id: z.string(),
  answer: z.string(),
  intent: z.string(),
  intent_label: z.string(),
  confidence: z.number(),
  citations: z.array(citationSchema),
  trace: z.array(traceStepSchema),
  verify: verifySchema,
  reflect: reflectSchema,
  used_llm: z.boolean(),
  suggested: z.array(z.string()),
  tool_name: z.string(),
  tool_result: z.record(z.string(), z.unknown()),
});

export const chatSessionsResponseSchema = z.object({
  items: z.array(z.object({ id: z.string(), title: z.string(), updated_at: z.string().nullable() })),
});

/* ------------------------------- 学生端 ------------------------------- */

export const studentInfoSchema = z.looseObject({
  student_id: z.string(),
  name: z.string(),
  college: z.string(),
  /* 可空：成绩单/素拓台账存在缺列的历史数据，缺字段不应让整页白屏 */
  major: z.string().nullable(),
  grade: z.number().nullable(),
  edu_type: z.string(),
  completed_semesters: z.number(),
  total_credits: z.number(),
  failed_courses: z.number(),
  updated_at: z.string().nullable(),
});

export const sutuoModuleSchema = z.looseObject({
  module: z.string(),
  name: z.string(),
  earned: z.number(),
  required: z.number().nullable(),
  suggested: z.number(),
  count: z.number(),
  gap: z.number(),
  passed: z.boolean(),
});

export const sutuoDiagnosisSchema = z.looseObject({
  edu_type: z.string(),
  total_required: z.number(),
  total_earned: z.number(),
  total_gap: z.number(),
  modules: z.array(sutuoModuleSchema),
  strict_ok: z.boolean(),
  balanced: z.boolean(),
  cross_ok: z.boolean(),
  verdict: z.string(),
  clause_refs: z.array(z.string()),
  version: z.string(),
});

export const sutuoPlanSchema = z.looseObject({
  plan: z.array(
    z.looseObject({
      module: z.string(),
      module_name: z.string(),
      gap: z.number(),
      options: z.array(
        z.looseObject({
          item_id: z.string(),
          name: z.string(),
          credits_each: z.number(),
          subtotal: z.number(),
          clause: z.string(),
        }),
      ),
    }),
  ),
  note: z.string(),
});

export const academicModuleSchema = z.looseObject({
  module: z.string(),
  name: z.string(),
  earned: z.number(),
  reference: z.number(),
  /**
   * 模块缺口可为 null（后端 W2 契约）：curriculum_ds.json 里模块 required 是占位估算值
   * （verified=false），此时后端不下发假缺口，而是给 null。
   * 特别注意：null 不等于 0——0 表示"已补齐"，两者在界面上必须区分。
   * 素拓模块（sutuoModuleSchema.gap）仍是必填数字，不受影响。
   */
  gap: z.number().nullable(),
  verified: z.boolean(),
});

export const academicProgressSchema = z.looseObject({
  found: z.boolean(),
  student: z.looseObject({
    student_id: z.string(),
    name: z.string(),
    college: z.string(),
    major: z.string().nullable(),
    grade: z.number().nullable(),
  }),
  curriculum: z.looseObject({ total_credits: z.number(), source: z.string() }),
  credits: z.looseObject({
    passed: z.number(),
    required: z.number(),
    remaining: z.number(),
    failed_count: z.number(),
    course_count: z.number(),
  }),
  failed_courses: z.array(z.string()),
  modules: z.array(academicModuleSchema),
  sutuo: sutuoDiagnosisSchema,
  sutuo_plan: sutuoPlanSchema,
  checklist: z.array(
    z.looseObject({ item: z.string(), ok: z.boolean(), detail: z.string(), source: z.string() }),
  ),
  ready: z.boolean(),
});

export const studentProfileSchema = z.looseObject({
  student: studentInfoSchema,
  sutuo: sutuoDiagnosisSchema,
  sutuo_plan: sutuoPlanSchema,
  academic: academicProgressSchema,
});

export const sutuoResponseSchema = z.looseObject({
  diagnosis: sutuoDiagnosisSchema,
  plan: sutuoPlanSchema,
});

export const academicResponseSchema = z.looseObject({ progress: academicProgressSchema });

/* ------------------------------- 教师端 ------------------------------- */

export const teacherOverviewRowSchema = z.looseObject({
  student_id: z.string(),
  name: z.string(),
  major: z.string().nullable(),
  grade: z.number().nullable(),
  sutuo_earned: z.number(),
  sutuo_required: z.number(),
  sutuo_gap: z.number(),
  failed_courses: z.number(),
  total_credits: z.number(),
  level: riskLevelSchema,
  label: z.string(),
  verdict: z.string(),
});

export const teacherOverviewSchema = z.looseObject({
  rows: z.array(teacherOverviewRowSchema),
  counts: z.record(z.string(), z.number()),
  total: z.number(),
  avg_earned: z.number(),
  need_attention: z.array(teacherOverviewRowSchema),
});

export const workloadRowSchema = z.looseObject({
  project_id: z.union([z.number(), z.string()]),
  title: z.string(),
  category: workloadCategorySchema,
  subcategory: z.string().nullable(),
  /* 表缺失 / 未获奖时后端这些数值位可能是 null，不能定为必填 */
  competition_type: competitionTypeSchema.nullable(),
  level: z.string().nullable(),
  award: z.string().nullable(),
  base_points: z.number().nullable(),
  share: z.number().nullable(),
  points: z.number().nullable(),
  eligible: z.boolean(),
  excluded_reason: z
    .enum(["duplicate_work", "first_advisor_cap", "invalid_share", "not_awarded", "table_missing"])
    .nullable(),
  table_id: z.string().nullable(),
  clause: z.string(),
});

export const workloadResponseSchema = z.looseObject({
  teacher_id: z.string(),
  year: z.number(),
  total: z.number(),
  high_quality_total: z.number(),
  general_total: z.number(),
  counts: z.record(z.string(), z.number()),
  rows: z.array(workloadRowSchema),
  limits: z.looseObject({
    first_advisor_min_share: z.number(),
    first_advisor_max_projects_per_type: z.number(),
    point_value_cny: z.number(),
    high_quality_cap_ratio: z.number(),
  }),
});

export const workloadRulesSchema = z.looseObject({
  meta: z.looseObject({ title: z.string(), doc_no: z.string(), version: z.string() }),
  tables: z.record(z.string(), z.looseObject({ caption: z.string(), rows: z.array(z.looseObject({})) })),
  rules: z.looseObject({
    first_advisor_min_share: z.number(),
    first_advisor_max_projects_per_type: z.number(),
    point_value_cny: z.number(),
    high_quality_cap_ratio: z.number(),
  }),
});

export const reviewResultSchema = z.looseObject({
  student_id: z.string(),
  name: z.string(),
  item_text: z.string(),
  item_id: z.string(),
  declared: z.number().nullable(),
  credits: z.number().nullable(),
  verdict: z.enum(["pass", "warn", "reject"]),
  reasons: z.array(z.string()),
  clause: z.string(),
  detail: z.string(),
  proof: z.string(),
  candidates: z
    .array(z.looseObject({ item_id: z.string(), name: z.string(), score: z.number() }))
    .default([]),
});

export const reviewResponseSchema = z.looseObject({
  batch: z.looseObject({
    results: z.array(reviewResultSchema),
    counts: z.record(z.string(), z.number()),
    total: z.number(),
    duplicates: z.array(z.looseObject({})),
    declared_sum: z.number(),
    calc_sum: z.number(),
    diff_sum: z.number(),
    pass_rate: z.number(),
    reviewer: z.string(),
    reviewed_at: z.string(),
  }),
});

export const replyResponseSchema = z.object({
  items: z.array(
    z.looseObject({
      student_id: z.string(),
      name: z.string(),
      item: z.string(),
      verdict: z.string(),
      text: z.string(),
    }),
  ),
});

export const summarizeResponseSchema = z.looseObject({
  text: z.string(),
  used_llm: z.boolean(),
  outline: z.array(z.string()),
});

export const teacherRulesResponseSchema = z.looseObject({
  explain: z.string(),
  catalog: z.array(
    z.looseObject({ clause: z.string(), title: z.string(), summary: z.string() }),
  ),
});

/* ------------------------------- 政策 / 管理端 ------------------------------- */

export const policyDocumentSchema = z.looseObject({
  id: z.number(),
  pack: z.string(),
  title: z.string(),
  doc_no: z.string().nullable(),
  issuer: z.string().nullable(),
  effective_date: z.string().nullable(),
  status: policyStatusSchema,
  current_version_id: z.number().nullable(),
  created_at: z.string().nullable(),
});

export const policyDocumentsResponseSchema = z.looseObject({
  items: z.array(policyDocumentSchema),
  total: z.number(),
});

export const policyVersionSchema = z.looseObject({
  id: z.number(),
  document_id: z.number(),
  version_label: z.string(),
  source_filename: z.string().nullable(),
  parsed_at: z.string().nullable(),
  published_at: z.string().nullable(),
  status: policyStatusSchema,
  clause_count: z.number().nullable(),
  table_count: z.number().nullable(),
  created_by: z.string().nullable(),
  notes: z.string().nullable(),
});

export const policyVersionsResponseSchema = z.looseObject({
  items: z.array(policyVersionSchema),
  total: z.number(),
});

export const policyDiffSchema = z.looseObject({
  added: z.array(z.string()),
  removed: z.array(z.string()),
  changed: z.array(
    z.looseObject({
      clause_key: z.string(),
      old: z.string(),
      new: z.string(),
      numeric_changes: z.array(z.looseObject({})),
    }),
  ),
  table_changes: z.array(z.looseObject({})),
  affected_packs: z.array(z.string()),
});

export const policySearchHitSchema = z.looseObject({
  chunk_id: z.string(),
  clause_key: z.string(),
  source: z.string(),
  title: z.string(),
  text: z.string(),
  snippet: z.string(),
  score: z.number(),
});

export const policySearchResponseSchema = z.looseObject({
  hits: z.array(policySearchHitSchema),
  citations: z.array(citationSchema),
});

export const policyUploadResponseSchema = z.looseObject({
  document_id: z.number(),
  version_id: z.number(),
  diff: policyDiffSchema,
  warnings: z.array(z.string()),
  status: policyStatusSchema,
  created_document: z.boolean(),
});

export const policyPublishResponseSchema = z.looseObject({
  ok: z.boolean(),
  document_id: z.number(),
  version_id: z.number(),
});

export const evalSummarySchema = z.looseObject({
  retrieval: z.record(z.string(), z.unknown()),
  answers: z.record(z.string(), z.unknown()),
  workload: z.record(z.string(), z.unknown()),
  latency: z.record(z.string(), z.unknown()),
  cost: z.record(z.string(), z.unknown()),
  generated_at: z.string(),
});

export const agentRunSchema = z.looseObject({
  id: z.string(),
  session_id: z.string().nullable(),
  user_id: z.string().nullable(),
  request_id: z.string(),
  query: z.string(),
  intent: z.string().nullable(),
  latency_ms: z.number().nullable(),
  tokens: z.number(),
  cost: z.number(),
  used_llm: z.boolean(),
  created_at: z.string(),
});

export const adminRunsResponseSchema = z.looseObject({ items: z.array(agentRunSchema) });

export const auditLogSchema = z.looseObject({
  id: z.number(),
  actor_id: z.string().nullable(),
  action: z.string(),
  target: z.string().nullable(),
  ip: z.string().nullable(),
  created_at: z.string(),
});

export const adminAuditResponseSchema = z.looseObject({ items: z.array(auditLogSchema) });

export const guidanceResponseSchema = z.looseObject({
  playbook_id: z.string(),
  title: z.string(),
  audience: z.string(),
  deadline: z.string().nullable(),
  steps: z.array(
    z.looseObject({
      title: z.string(),
      detail: z.string(),
      deadline: z.string().nullable(),
      materials: z.array(z.string()),
      clause_refs: z.array(z.string()),
      tool: z.string().nullable(),
    }),
  ),
  risks: z.array(z.string()),
  citations: z.array(citationSchema),
});
