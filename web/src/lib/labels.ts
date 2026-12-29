/**
 * 展示标签映射：枚举来自契约 §0 / §2.2 与 C2 真实响应。
 * 真实响应自带中文 label（如 overview.label）时优先用响应的，本文件只做兜底与字段拼接。
 */
import type { RiskLevel, Role, WorkloadCategory, ExcludedReason, PolicyStatus } from "./types";

export const ROLE_LABELS: Record<Role, string> = {
  student: "学生",
  teacher: "教师",
  admin: "管理员",
};

export const ROLE_HOME: Record<Role, string> = {
  student: "/student",
  teacher: "/teacher/workload",
  admin: "/admin/eval",
};

export const RISK_LABELS: Record<RiskLevel, string> = {
  ok: "正常",
  watch: "关注",
  risk: "重点预警",
};

export const WORKLOAD_CATEGORY_LABELS: Record<WorkloadCategory, string> = {
  high_breakthrough: "高质量突破性成果",
  high_excellent: "高质量优秀成果",
  general: "一般性成果",
};

export const COMPETITION_TYPE_LABELS: Record<string, string> = {
  top_competition: "高层次竞赛",
  challenge_cup_special: "挑战杯专项",
  high_discipline: "高水平学科竞赛",
  arts_sports: "文艺体育竞赛",
  dachuang: "大学生创新创业训练",
  social_practice: "社会实践",
  student_org: "学生组织",
  general_discipline: "一般学科竞赛",
  school_dachuang: "校级大创",
};

export const EXCLUDED_REASON_LABELS: Record<ExcludedReason, string> = {
  duplicate_work: "同作品重复（只计最高）",
  first_advisor_cap: "超第一指导教师上限",
  invalid_share: "分配比例不合法",
  not_awarded: "未获奖/未完成",
  table_missing: "规则表缺项",
};

export const POLICY_STATUS_LABELS: Record<PolicyStatus, string> = {
  draft: "草稿",
  published: "已发布",
  archived: "已归档",
};

export const VERDICT_LABELS: Record<string, string> = {
  pass: "通过",
  warn: "待核实",
  reject: "退回",
};

export const INTENT_LABELS: Record<string, string> = {
  sutuo_calc: "素拓计分",
  sutuo_rules: "素拓规则",
  sutuo_diagnose: "素拓诊断",
  sutuo_diff: "新旧对照",
  academic_progress: "毕业体检",
  process_guide: "办事流程",
  course_rules: "选课规则",
  handbook_qa: "手册问答",
  teacher_workload: "教师工作量",
  policy_guidance: "政策指引",
  auth_required: "需要登录",
};

export const PACK_LABELS: Record<string, string> = {
  sutuo: "素拓学分",
  workload: "教师工作量",
  handbook: "学生手册",
  dachuang: "大创计划",
};

export const ANONYMOUS_INTENT_LABELS = [
  "素拓规则",
  "素拓计分",
  "新旧对照",
  "办事流程",
  "选课规则",
  "手册问答",
  "政策指引",
];
