import { describe, expect, it } from "vitest";

import {
  academicResponseSchema,
  reviewResponseSchema,
  studentInfoSchema,
  studentProfileSchema,
  teacherOverviewRowSchema,
  teacherOverviewSchema,
  workloadRowSchema,
  workloadResponseSchema,
} from "@/lib/schemas";
import { STUDENT_PROFILE, TEACHER_OVERVIEW, WORKLOAD_RESPONSE } from "@/lib/mock-data";

describe("schemas：可空字段不再导致整页白屏", () => {
  it("studentInfoSchema 接受 grade/major 为 null（历史脏数据）", () => {
    const row = {
      student_id: "9900000003",
      name: "示例学生03",
      college: "示例学院",
      major: null,
      grade: null,
      edu_type: "本科",
      completed_semesters: 6,
      total_credits: 140,
      failed_courses: 0,
      updated_at: null,
    };
    const parsed = studentInfoSchema.parse(row);
    expect(parsed.major).toBeNull();
    expect(parsed.grade).toBeNull();
  });

  it("studentProfileSchema 接受 academic.student 缺学院/专业字段", () => {
    const profile = JSON.parse(JSON.stringify(STUDENT_PROFILE)) as Record<string, unknown>;
    const academic = profile.academic as Record<string, unknown>;
    const student = academic.student as Record<string, unknown>;
    student.major = null;
    student.grade = null;
    expect(() => studentProfileSchema.parse(profile)).not.toThrow();
  });

  it("teacherOverviewRowSchema 接受 major/grade 为 null", () => {
    const row = {
      student_id: "9900000003",
      name: "示例学生03",
      major: null,
      grade: null,
      sutuo_earned: 1.6,
      sutuo_required: 4,
      sutuo_gap: 2.4,
      failed_courses: 0,
      total_credits: 45,
      level: "watch",
      label: "关注",
      verdict: "素拓缺口较大",
    };
    expect(() => teacherOverviewRowSchema.parse(row)).not.toThrow();
  });

  it("workloadRowSchema 接受 competition_type/base_points/points 为 null（表缺项）", () => {
    const row = {
      project_id: 1,
      title: "某竞赛",
      category: "general",
      subcategory: null,
      competition_type: null,
      level: null,
      award: null,
      base_points: null,
      share: null,
      points: null,
      eligible: false,
      excluded_reason: "table_missing",
      table_id: null,
      clause: "第九条",
    };
    const parsed = workloadRowSchema.parse(row) as Record<string, unknown>;
    expect(parsed.competition_type).toBeNull();
    expect(parsed.base_points).toBeNull();
    expect(parsed.points).toBeNull();
  });

  it("reviewResultSchema 的 candidates 缺失时默认 []（不是 undefined）", () => {
    const batch = {
      results: [
        {
          student_id: "9900000003",
          name: "示例学生03",
          item_text: "省级竞赛二等奖",
          item_id: "x",
          declared: 10,
          credits: 10,
          verdict: "pass",
          reasons: [],
          clause: "附件1",
          detail: "",
          proof: "",
          // 故意不提供 candidates
        },
      ],
      counts: { pass: 1, warn: 0, reject: 0 },
      total: 1,
      duplicates: [],
      declared_sum: 10,
      calc_sum: 10,
      diff_sum: 0,
      pass_rate: 1,
      reviewer: "测试",
      reviewed_at: "2026-11-26 14:30:00",
    };
    const parsed = reviewResponseSchema.parse({ batch }) as {
      batch: { results: Array<{ candidates: unknown[] }> };
    };
    expect(parsed.batch.results[0].candidates).toEqual([]);
  });

  it("workloadResponseSchema / teacherOverviewSchema 仍能解析真实形状", () => {
    expect(() => workloadResponseSchema.parse(WORKLOAD_RESPONSE)).not.toThrow();
    expect(() => teacherOverviewSchema.parse(TEACHER_OVERVIEW)).not.toThrow();
    expect(() => academicResponseSchema.parse({ progress: STUDENT_PROFILE.academic })).not.toThrow();
  });
});
