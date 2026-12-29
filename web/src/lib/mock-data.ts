/**
 * 离线 mock 数据（仅 VITE_USE_MOCK=1，D2 起只是离线 fallback，验收路径直连真实 API）。
 * 形状逐字段对齐 C2 真实响应（2026-11-26 联调实测），避免 mock 与真机漂移。
 */
import type {
  AcademicProgress,
  AcademicResponse,
  AdminAuditResponse,
  AdminRunsResponse,
  AuthUser,
  Citation,
  EvalSummary,
  GuidanceResponse,
  PolicyDiff,
  PolicyDocument,
  PolicyVersion,
  ReplyItem,
  ReviewBatch,
  ReviewResult,
  Role,
  StudentInfo,
  StudentProfileResponse,
  SummarizeResponse,
  SutuoDiagnosis,
  SutuoPlan,
  SutuoResponse,
  TeacherOverviewResponse,
  TeacherRulesResponse,
  WorkloadResponse,
  WorkloadRules,
} from "./types";

export const MOCK_UPDATED_AT = "2026-11-26T14:30:00Z";

/* ------------------------------ 演示账号 ------------------------------ */

export const DEMO_USERS: Record<Role, AuthUser> = {
  student: {
    user_id: "u-9900000003",
    role: "student",
    display_name: "示例学生03",
    college: "示例学院",
    scope: "本人",
    student_id: "9900000003",
    teacher_id: null,
  },
  teacher: {
    user_id: "u-T9900001",
    role: "teacher",
    display_name: "示例教师01",
    college: "示例学院",
    scope: "学院",
    student_id: null,
    teacher_id: "T9900001",
  },
  admin: {
    user_id: "u-T9900002",
    role: "admin",
    display_name: "示例管理员01",
    college: "示例学院",
    scope: "全校",
    student_id: null,
    teacher_id: "T9900002",
  },
};

/* ------------------------------ 学生端 ------------------------------ */

const STUDENT: StudentInfo = {
  student_id: "9900000003",
  name: "示例学生03",
  college: "示例学院",
  major: "演示数据技术",
  grade: 2023,
  edu_type: "本科",
  completed_semesters: 6,
  total_credits: 140,
  failed_courses: 0,
  updated_at: MOCK_UPDATED_AT,
};

const SUTUO: SutuoDiagnosis = {
  edu_type: "本科",
  total_required: 4,
  total_earned: 8.3,
  total_gap: 0,
  modules: [
    { module: "academic", name: "学术科技与专业技能", earned: 4.5, required: null, suggested: 2, count: 3, gap: 0, passed: true },
    { module: "arts", name: "文化艺术与体育竞技", earned: 0.8, required: null, suggested: 1, count: 2, gap: 0.2, passed: false },
    { module: "practice", name: "社会实践与志愿服务", earned: 3, required: null, suggested: 1, count: 3, gap: 0, passed: true },
  ],
  strict_ok: true,
  balanced: false,
  cross_ok: true,
  verdict: "总学分已修满，但模块分布不均衡，建议补齐薄弱模块（2026 年修订版只看总学分，模块分布仅为规划建议）",
  clause_refs: [
    "第十一条：素质拓展学分最迟于毕业前一个学期期末前修满，未修满无法毕业。",
    "附件2：各模块参考分值用于规划建议，不作为毕业硬性门槛。",
  ],
  version: "2026",
};

const SUTUO_PLAN: SutuoPlan = {
  plan: [
    {
      module: "arts",
      module_name: "文化艺术与体育竞技",
      gap: 0.2,
      options: [
        { item_id: "arts_reading", name: "读书体会或读书笔记", params: { option: "评定合格", times: 1 }, credits_each: 0.2, times: 1, subtotal: 0.2, clause: "附件2 表2" },
        { item_id: "arts_fitness", name: "学生体质健康奖", params: { option: "合格（60-75 分）" }, credits_each: 0.2, times: 1, subtotal: 0.2, clause: "附件2 表2" },
      ],
    },
  ],
  note: "以上为规划参考路径，任选其一即可填平缺口；实际认定以校素拓中心公布的活动为准。",
};

const ACADEMIC: AcademicProgress = {
  found: true,
  student: { student_id: "9900000003", name: "示例学生03", college: "示例学院", major: "演示数据技术", grade: 2023, completed_semesters: 6 },
  curriculum: {
    total_credits: 162,
    modules_verified: false,
    source: "https://example.invalid/",
    note: "总学分 162 来自学校官网专业介绍页并已核对；模块学分为占位估算值。",
  },
  credits: { passed: 140, required: 162, remaining: 22, failed_count: 0, course_count: 49 },
  failed_courses: [],
  // 与后端契约一致：verified=false 的模块 reference 只是占位估算值，
  // 后端不下发假缺口（gap=null），mock 也必须这样，否则前端会以为 gap 永远是数字。
  modules: [
    { module: "general_required", name: "通识必修", earned: 37, reference: 40, gap: null, verified: false },
    { module: "general_elective", name: "通识选修", earned: 10, reference: 8, gap: null, verified: false },
    { module: "discipline_base", name: "学科基础", earned: 26, reference: 30, gap: null, verified: false },
    { module: "major_required", name: "专业必修", earned: 54, reference: 28, gap: null, verified: false },
    { module: "major_elective", name: "专业选修", earned: 0, reference: 16, gap: null, verified: false },
    { module: "practice", name: "集中实践环节", earned: 13, reference: 36, gap: null, verified: false },
    { module: "sutuo", name: "素质拓展", earned: 0, reference: 4, gap: 4, verified: true },
  ],
  sutuo: SUTUO,
  sutuo_plan: SUTUO_PLAN,
  checklist: [
    { item: "总学分", ok: false, detail: "已修 140 / 需 162 学分", source: "学校官网专业介绍页" },
    { item: "必修课程无挂科", ok: true, detail: "全部通过", source: "教务系统成绩" },
    { item: "素质拓展学分", ok: true, detail: "已获 8.3 / 需 4 学分", source: "《大学生素质拓展学分实施办法》" },
    { item: "毕业设计（论文）", ok: false, detail: "未完成（以学院安排为准）", source: "培养方案实践环节" },
  ],
  ready: false,
};

export const STUDENT_PROFILE: StudentProfileResponse = {
  student: STUDENT,
  sutuo: SUTUO,
  sutuo_plan: SUTUO_PLAN,
  academic: ACADEMIC,
};

export const SUTUO_RESPONSE: SutuoResponse = { diagnosis: SUTUO, plan: SUTUO_PLAN };
export const ACADEMIC_RESPONSE: AcademicResponse = { progress: ACADEMIC };

/* ------------------------------ 教师端 ------------------------------ */

const OVERVIEW_ROWS = [
  {
    student_id: "9900000002", name: "示例学生02", major: "演示数据技术", grade: 2025, edu_type: "本科",
    sutuo_earned: 1.6, sutuo_required: 4, sutuo_gap: 2.4, failed_courses: 0, total_credits: 45,
    level: "risk" as const, label: "重点预警", verdict: "未达标，还差 2.4 学分",
  },
  {
    student_id: "9900000001", name: "示例学生01", major: "演示数据技术", grade: 2024, edu_type: "本科",
    sutuo_earned: 6.3, sutuo_required: 4, sutuo_gap: 0, failed_courses: 1, total_credits: 85,
    level: "watch" as const, label: "关注", verdict: "已达标（总学分已修满，三个模块分布正常）",
  },
  {
    student_id: "9900000003", name: "示例学生03", major: "演示数据技术", grade: 2023, edu_type: "本科",
    sutuo_earned: 8.3, sutuo_required: 4, sutuo_gap: 0, failed_courses: 0, total_credits: 140,
    level: "ok" as const, label: "正常", verdict: "总学分已修满，但模块分布不均衡，建议补齐薄弱模块",
  },
];

export const TEACHER_OVERVIEW: TeacherOverviewResponse = {
  rows: OVERVIEW_ROWS,
  counts: { ok: 1, watch: 1, risk: 1 },
  total: 3,
  avg_earned: 5.4,
  need_attention: OVERVIEW_ROWS.filter((row) => row.level !== "ok"),
};

export const WORKLOAD_RESPONSE: WorkloadResponse = {
  teacher_id: "T9900001",
  year: 2024,
  total: 3261,
  high_quality_total: 3258,
  general_total: 3,
  counts: { projects: 4, counted: 2, excluded: 2 },
  rows: [
    {
      project_id: 1, title: "智能巡检机器人（虚构）", category: "high_breakthrough", subcategory: "中国国际大学生创新大赛",
      competition_type: "top_competition", level: "国家级", award: "金奖", base_points: 20, share: 0.5, points: 14,
      eligible: true, excluded_reason: null, table_id: "T1", clause: "示例第 1 表",
      special_type: null, team_level: null, service_years: null,
    },
    {
      project_id: 4, title: "全国大学生数学建模竞赛（虚构）", category: "high_excellent", subcategory: "学科专业竞赛",
      competition_type: "high_discipline", level: "国家级", award: "二等奖", base_points: 12, share: 1, points: 12,
      eligible: true, excluded_reason: null, table_id: "T3", clause: "示例第 3 表",
      special_type: null, team_level: null, service_years: null,
    },
    {
      project_id: 2, title: "智能巡检机器人（虚构）", category: "high_excellent", subcategory: "中国国际大学生创新大赛",
      competition_type: "top_competition", level: "省级", award: "金奖", base_points: 600, share: 0.4, points: 240,
      eligible: false, excluded_reason: "duplicate_work", table_id: "T3", clause: "第十二条（一）1",
      special_type: null, team_level: null, service_years: null,
    },
    {
      project_id: 13, title: "软件测试竞赛市赛（虚构）", category: "high_excellent", subcategory: "学科专业竞赛",
      competition_type: "high_discipline", level: "厅级", award: "第一顺位奖", base_points: 20, share: 1, points: 20,
      eligible: false, excluded_reason: "first_advisor_cap", table_id: "T6", clause: "第十二条（二）4",
      special_type: null, team_level: null, service_years: null,
    },
  ],
  limits: {
    first_advisor_min_share: 0.4,
    first_advisor_max_projects_per_type: 4,
    point_value_cny: 0,
    high_quality_cap_ratio: 0.15,
    round_decimals: 2,
    cap_applies_to: ["top_competition", "challenge_cup_special", "high_discipline", "arts_sports", "general_discipline"],
    same_work_same_year_highest_only: true,
    high_quality_cap_note: "该示例仅计算工作量分值。",
  },
};

export const WORKLOAD_RULES: WorkloadRules = {
  meta: {
    title: "示例高校指导工作量规则",
    doc_no: "DEMO-WORKLOAD",
    issuer: "示例高校",
    effective_from: "2024-03-01",
    version: "2024.1",
    source_url: "https://example.invalid/",
  },
  tables: {
    T1: { caption: "演示工作量表 1", clause: "示例第 1 表", rows: [
      { level: "国家级", award: "金奖", points: 20 },
      { level: "国家级", award: "银奖", points: 14 },
    ] },
    T3: { caption: "演示工作量表 3", clause: "示例第 3 表", rows: [
      { level: "国家级", award: "一等奖", points: 18 },
      { level: "国家级", award: "二等奖", points: 12 },
    ] },
  },
  categories: {
    high_breakthrough: { tables: ["T1", "T2"], competition_types: ["top_competition"] },
    high_excellent: { tables: ["T3", "T4", "T5", "T6", "T7", "T8"], competition_types: ["top_competition", "challenge_cup_special", "high_discipline", "arts_sports", "dachuang", "social_practice", "student_org"] },
    general: { tables: ["T9", "T10"], competition_types: ["general_discipline", "school_dachuang"] },
  },
  rules: {
    first_advisor_min_share: 0.4,
    first_advisor_max_projects_per_type: 4,
    same_work_same_year_highest_only: true,
    point_value_cny: 0,
    high_quality_cap_ratio: 0.15,
    round_decimals: 2,
  },
  competition_types: {
    top_competition: "高层次竞赛（中国高等教育学会榜单内）",
    challenge_cup_special: "“挑战杯”专项赛",
    high_discipline: "高水平学科竞赛",
    arts_sports: "文艺体育竞赛",
    dachuang: "大学生创新创业训练计划",
    social_practice: "社会实践",
    student_org: "学生组织",
    general_discipline: "一般学科竞赛",
    school_dachuang: "校级大创",
  },
  special_rules: {
    social_practice_team: { points: { 校级重点团队: 9, 省级重点团队: 18, 国家级重点团队: 24 }, dedupe: "same_team_highest", clause: "第十二条（四）2" },
    student_org: { points_per_year: 7, clause: "第十二条（四）1" },
  },
};

const REVIEW_RESULTS: ReviewResult[] = [
  {
    student_id: "9900000003", name: "示例学生03", item_text: "志愿服务", item_id: "practice_volunteer", module: "practice",
    declared: 0.4, credits: 0.4, legacy_credits: null, verdict: "pass", reasons: [], clause: "附件3 表1",
    detail: "6 小时 = 2 个 3 小时单位，计 0.4 学分", proof: "志愿服务平台时长记录", match_score: 1, candidates: [],
  },
  {
    student_id: "9900000002", name: "示例学生02", item_text: "学术报告", item_id: "academic_report", module: "academic",
    declared: 0.6, credits: 0.4, legacy_credits: 0.2, verdict: "warn",
    reasons: ["申报 0.6 分高于按规则复算的 0.4 分，多报 0.2 分，以规则为准"], clause: "附件2 表1",
    detail: "听学术报告 3 次，按 0.4 学分计", proof: "签到表", match_score: 0.92, candidates: [],
  },
];

export const REVIEW_BATCH: ReviewBatch = {
  results: REVIEW_RESULTS,
  counts: { pass: 1, warn: 1, reject: 0 },
  total: 2,
  duplicates: [],
  declared_sum: 1,
  calc_sum: 0.8,
  diff_sum: 0.2,
  pass_rate: 0.5,
  reviewer: "示例教师01",
  reviewed_at: MOCK_UPDATED_AT,
};

export const REPLY_ITEMS: ReplyItem[] = [
  {
    student_id: "9900000002", name: "示例学生02", item: "学术报告", verdict: "待核实",
    text: "示例学生02：\n\n你提交的「学术报告」已审核完毕。\n\n审核结论：**待核实**。申报 0.6 分高于按规则复算的 0.4 分，以规则为准。",
  },
];

export const SUMMARIZE_RESULT: SummarizeResponse = {
  text: "## 材料综述\n\n本批次共 2 份材料，合计有效文字约 120 字。\n\n- 志愿服务时长记录完整\n- 学术报告签到表清晰\n\n建议：对多报分值统一按规则复算后回复学生。",
  used_llm: false,
  outline: ["志愿证明.pdf（.pdf，60 字）", "签到表.jpg（.jpg，60 字）"],
  error: "",
};

export const TEACHER_RULES: TeacherRulesResponse = {
  explain: "05_大创计划管理办法.md · 大学生创新训练计划管理办法（2026 年修订）",
  catalog: [
    { clause: "附件1 表1", title: "中国国际大学生创新大赛、“挑战杯”大挑/小挑、全国大学生职业规划大赛", summary: "院赛获奖按「一般性学科竞赛」的院级标准计分。" },
    { clause: "第十一条", title: "素质拓展学分修满时限", summary: "最迟于毕业前一个学期期末前修满，未修满无法毕业。" },
  ],
  hits: [],
};

export const GUIDANCE_LIBRARY: Record<string, GuidanceResponse> = {
  sutuo_activity_apply: {
    playbook_id: "sutuo_activity_apply",
    title: "素拓活动申报与认定",
    audience: "学生 / 班委",
    deadline: "活动结束后 7 天内提交",
    steps: [
      { title: "确认活动是否在计分目录", detail: "在附件 2 计分表检索活动名称；不在目录内的需先走学院认定。", deadline: "活动前 3 天", materials: ["活动通知"], clause_refs: ["附件2"], tool: null },
      { title: "提交申报材料", detail: "按「学号-姓名-项目」命名上传证书、通知与成员名单。", deadline: "活动结束后 7 天内", materials: ["获奖证书", "参赛通知", "成员名单"], clause_refs: ["第三条（三）"], tool: "sutuo_calc" },
    ],
    risks: ["同名活动不同年度可能对应不同分值，注意区分新/旧办法。", "材料命名不规范会被退回。"],
    citations: [{ source: "sutuo_2026.md", heading: "附件2 计分表", clause: "第三条（二）", score: 0.92, snippet: "志愿服务示例每累计 4 小时计 0.4 分。" }],
  },
  sutuo_credit_review: {
    playbook_id: "sutuo_credit_review",
    title: "素拓学分申报材料审核",
    audience: "学院素拓中心 / 辅导员 / 学生干部",
    deadline: "素拓学分最迟于毕业前一个学期期末前修满",
    steps: [
      { title: "审核前置条件", detail: "先核对申报人资格、修读时限、材料真实性与是否重复计分。", deadline: null, materials: ["学生证", "申报表"], clause_refs: ["sutuo:sutuo_materials:h4"], tool: "policy_search" },
      { title: "按活动类型核对材料", detail: "竞赛类核对获奖文件、奖状、报名表与团队名单。", deadline: null, materials: ["获奖证书", "团队名单"], clause_refs: ["sutuo:sutuo_materials:h8"], tool: "policy_search" },
    ],
    risks: ["材料不真实：弄虚作假者取消本学年全部申报资格。", "同一作品重复申报只计最高分。"],
    citations: [{ source: "sutuo_materials.md", heading: "审核要点", clause: "附件1", score: 0.9, snippet: "材料缺项时记录原因并退回补正。" }],
  },
  workload_statistics: {
    playbook_id: "workload_statistics",
    title: "教师指导工作量统计",
    audience: "任课教师 / 学院管理岗",
    deadline: "每年 12 月 31 日前完成公示",
    steps: [
      { title: "核对项目清单", detail: "从学院项目库导出本年度指导项目，确认指导教师顺序与分配比例。", deadline: "12 月 20 日前", materials: ["项目清单"], clause_refs: ["第九条"], tool: "teacher_workload" },
      { title: "检查 4 项上限与去重", detail: "同一类型第一指导教师最多 4 项，同作品同年只计最高。", deadline: "1 个工作日", materials: [], clause_refs: ["第十二条"], tool: "teacher_workload" },
    ],
    risks: ["分配比例非法时系统整单拒绝，不会静默取整。", "超 4 项只剔除合计，明细仍需保留供核对。"],
    citations: [{ source: "10_素拓指导教师工作量计算办法.md", heading: "第十二条", clause: "第十二条（二）4", score: 0.9, snippet: "同一类型第一指导教师每年最多计 4 项。" }],
  },
  dachuang_closeout: {
    playbook_id: "dachuang_closeout",
    title: "大创项目结题",
    audience: "项目负责人 / 指导教师",
    deadline: "2027-03-15",
    steps: [
      { title: "补齐结题材料", detail: "结题报告、成果支撑材料、经费决算。", deadline: "结题答辩前 5 天", materials: ["结题报告", "成果清单", "经费决算"], clause_refs: ["附件2 表5"], tool: null },
      { title: "成果对标计分表", detail: "确认成果级别（国家级/省级）与结题结论（优秀/合格）。", deadline: "结题前", materials: [], clause_refs: ["附件2"], tool: "sutuo_calc" },
    ],
    risks: ["结题「优秀」与「合格」分值不同，需写明结论。", "未按期结题不能计分。"],
    citations: [{ source: "05_大创计划管理办法.md", heading: "结题管理", clause: "第二十条", score: 0.88, snippet: "未按期结题的项目不予认定。" }],
  },
};

/* ------------------------------ 政策 / 管理端 ------------------------------ */

export const POLICY_DOCUMENTS: PolicyDocument[] = [
  {
    id: 1, document_id: 1, pack: "sutuo", title: "素拓学分认定测试办法（mock）", doc_no: "示例〔2026〕99号",
    issuer: "教务处", effective_date: "2026-09-01", status: "published", current_version_id: 1,
    created_at: MOCK_UPDATED_AT, current_version_label: "2026.1", version_count: 2,
  },
];

export const POLICY_VERSIONS: PolicyVersion[] = [
  {
    id: 1, version_id: 1, document_id: 1, version_label: "2026.1", source_filename: "policy-sample.md",
    source_hash: "sha256:mock-1", page_count: null, parsed_at: MOCK_UPDATED_AT, published_at: MOCK_UPDATED_AT,
    status: "published", parser_version: "policy-compiler-2026.1", created_by: "u-T9900002", notes: "",
    clause_count: 4, table_count: 0,
  },
  {
    id: 2, version_id: 2, document_id: 1, version_label: "2026.2", source_filename: "policy-sample-v2.md",
    source_hash: "sha256:mock-2", page_count: null, parsed_at: MOCK_UPDATED_AT, published_at: null,
    status: "draft", parser_version: "policy-compiler-2026.1", created_by: "u-T9900002", notes: "第二版",
    clause_count: 4, table_count: 0,
  },
];

export const POLICY_DIFF: PolicyDiff = {
  added: ["sutuo:示例〔2026〕99号:第一条:1", "sutuo:示例〔2026〕99号:第二条:2"],
  removed: [],
  changed: [
    {
      clause_key: "sutuo:示例〔2026〕99号:第二条:2",
      old: "省级学科竞赛二等奖计 2 学分；国家级一等奖计 4 学分。",
      new: "省级学科竞赛二等奖计 2.5 学分；国家级一等奖计 4 学分。",
      fields: ["text"],
      numeric_changes: [{ old: "2", new: "2.5" }],
    },
  ],
  table_changes: [],
  affected_packs: ["sutuo"],
  rule_hints: [{ pack: "sutuo", file: "config/rules/sutuo_rules.json", note: "规则 JSON 不自动修改：确认差异后人工同步并运行合成规则测试。" }],
  summary: { added: 2, removed: 0, changed: 1, table_changes: 0 },
};

export const POLICY_SEARCH_CITATIONS: Citation[] = [
  { source: "policy-sample.md", heading: "素拓学分认定测试办法 › 第一条 适用范围", clause: "第一条", score: 0.92, snippet: "本办法适用于全日制本科学生素质拓展学分的认定与审核。" },
];

export const EVAL_SUMMARY: EvalSummary = {
  retrieval: { intent_accuracy: 0.91, item_accuracy: 0.87, credits_accuracy: 0.89, citation_accuracy: 0.86, samples: 120 },
  answers: { correct: 108, total: 120 },
  workload: { tables: 10, categories: 3, special_rules: 2, version: "2024.1" },
  latency: { count: 120, avg_ms: 820, p95_ms: 2450 },
  cost: { total: 1.44, avg: 0.012, tokens: 218400, used_llm: 120 },
  generated_at: MOCK_UPDATED_AT,
  report_file: "eval/reports",
};

export const ADMIN_RUNS: AdminRunsResponse = {
  items: [
    {
      id: "run-mock-0002", session_id: "sess-mock-1", user_id: "u-9900000003", request_id: "req-mock-0002",
      query: "省级竞赛二等奖加几分？", intent: "sutuo_calc", latency_ms: 820, tokens: 1820, cost: 0.012,
      used_llm: false, created_at: MOCK_UPDATED_AT,
    },
    {
      id: "run-mock-0001", session_id: null, user_id: null, request_id: "req-mock-0001",
      query: "素拓认定流程要准备什么材料？", intent: "sutuo_rules", latency_ms: 640, tokens: 0, cost: 0,
      used_llm: false, created_at: MOCK_UPDATED_AT,
    },
  ],
};

export const ADMIN_AUDIT: AdminAuditResponse = {
  items: [
    { id: 2, actor_id: "u-T9900002", action: "policy.publish", target: "policy_version:1", ip: "127.0.0.1", created_at: MOCK_UPDATED_AT },
    { id: 1, actor_id: "u-T9900001", action: "workload.query", target: "teacher:T9900001", ip: "127.0.0.1", created_at: MOCK_UPDATED_AT },
  ],
};

export const CHAT_ANSWERS: Record<string, string> = {
  sutuo_calc:
    "**学术科技与专业技能 › 一般性学科竞赛**\n\n本次可记 **1.5 学分**。\n\n- 级别：省级、奖项：第二顺位奖\n- 计分依据：附件1 表2\n\n同一作品同一年只计最高一项；团队折算：负责人 1×、核心成员 0.75×、一般成员 0.5×。",
  sutuo_rules:
    "素拓学分最迟于毕业前一个学期期末前修满（第十一条）。2026 年修订版只看总学分，模块分布为规划建议。\n\n需要材料：获奖证书、参赛通知、成员名单；材料缺失会退回补正。",
  policy_guidance:
    "素拓认定按「学生提交 → 班委初审 → 学院复核 → 教务处抽查」四步走：\n\n1. 学生在线提交材料（学号-姓名-项目）\n2. 班委按附件 2 计分表核对\n3. 学院 3 个工作日内复核并公示 3 天\n4. 教务处每学期抽查 10%",
};

export const SUGGESTED_QUESTIONS: Record<string, string[]> = {
  sutuo_calc: ["省级竞赛二等奖加几分？", "同一作品省赛国赛都获奖怎么算？", "志愿服务 6 小时算多少分？"],
  sutuo_rules: ["素拓认定流程要准备什么材料？", "素拓学分最晚什么时候修满？", "竞赛类需要哪些证明材料？"],
  anonymous: ["素拓规则是什么？", "省级竞赛二等奖加几分？", "素拓认定要准备什么材料？", "大创结题流程？"],
};
