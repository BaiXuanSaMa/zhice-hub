import { beforeEach, describe, expect, it } from "vitest";

import * as api from "@/lib/api";
import { resetMockState } from "@/lib/mock";
import { mockChatStream, MOCK_STREAM_ERROR_HINT } from "@/lib/mock";
import { REVIEW_SAMPLE_HEADERS, REVIEW_SAMPLE_ROWS } from "@/lib/review-sample";

const STUDENT = { role: "student" as const, username: "9900000003", password: "demo123" };
const TEACHER = { role: "teacher" as const, username: "T9900001", password: "demo123" };
const ADMIN = { role: "admin" as const, username: "T9900002", password: "demo123" };

describe("api 客户端（离线 mock 模式，形状对齐 C2 真实响应）", () => {
  beforeEach(() => {
    resetMockState();
  });

  it("未登录 /auth/me 返回 401 AUTH_REQUIRED 信封", async () => {
    await expect(api.fetchMe()).rejects.toMatchObject({ code: "AUTH_REQUIRED", status: 401 });
  });

  it("登录返回 AuthUser；学生端数据通过 Zod 校验", async () => {
    const user = await api.login(STUDENT);
    expect(user.role).toBe("student");
    expect(user.student_id).toBe("9900000003");

    const profile = await api.fetchStudentProfile();
    expect(profile.student.name).toBe("示例学生03");
    expect(profile.sutuo.modules.length).toBeGreaterThan(0);
    expect(profile.academic.credits.required).toBeGreaterThan(0);

    const sutuo = await api.fetchStudentSutuo();
    expect(sutuo.diagnosis.total_required).toBeGreaterThan(0);
    expect(Array.isArray(sutuo.plan.plan)).toBe(true);
  });

  it("学生访问教师端点返回 403（CR-06 不在前端绕过）", async () => {
    await api.login(STUDENT);
    await expect(api.fetchTeacherOverview()).rejects.toMatchObject({ code: "FORBIDDEN", status: 403 });
  });

  it("教师工作量 / 规则 / 初审 / 指引 真实形状", async () => {
    await api.login(TEACHER);

    const workload = await api.fetchTeacherWorkload({ year: 2024 });
    expect(workload.teacher_id).toBe("T9900001");
    expect(workload.rows.some((row) => !row.eligible)).toBe(true);

    const rules = await api.fetchWorkloadRules();
    expect(rules.rules.point_value_cny).toBe(0);

    const review = await api.fetchTeacherReview(
      REVIEW_SAMPLE_ROWS as unknown as Record<string, unknown>[],
      REVIEW_SAMPLE_HEADERS,
    );
    expect(review.batch.results.length).toBeGreaterThan(0);
    expect(review.batch.counts.pass + review.batch.counts.warn + review.batch.counts.reject).toBe(
      review.batch.results.length,
    );

    const guidance = await api.fetchTeacherGuidance("sutuo_credit_review");
    expect(guidance.steps.length).toBeGreaterThan(0);

    await expect(api.fetchTeacherWorkload({ year: 2024, teacher_id: "T9900003" })).rejects.toMatchObject({
      code: "FORBIDDEN",
    });
  });

  it("管理员：政策库 / 评测 / 运行 / 审计", async () => {
    await api.login(ADMIN);
    const documents = await api.fetchPolicyDocuments();
    expect(documents.total).toBe(documents.items.length);

    const evalSummary = await api.fetchEvalSummary();
    expect(evalSummary.generated_at).toBeTruthy();

    const runs = await api.fetchAdminRuns(5);
    expect(runs.items.length).toBeGreaterThan(0);
    expect(runs.items.some((run) => run.user_id === null)).toBe(true);

    const audit = await api.fetchAdminAudit(5);
    expect(audit.items.length).toBeGreaterThan(0);

    const search = await api.searchPolicy("素拓", "all");
    expect(search.hits.length).toBeGreaterThan(0);
  });

  it("CR-08：匿名问制度可用；匿名问个人数据返回登录提示（200）", async () => {
    const rules = await api.sendChat({ message: "素拓规则是什么？", session_id: null });
    expect(rules.intent).not.toBe("auth_required");

    const personal = await api.sendChat({ message: "我的素拓还差多少分？", session_id: null });
    expect(personal.intent).toBe("auth_required");
    expect(personal.session_id).toBe("");
    expect(personal.answer).toContain("请先登录");
  });

  it("mock SSE 的 error 流以 error 终止且不补 done（CR-07）", async () => {
    const events = [];
    for await (const event of mockChatStream("匿名提问 " + MOCK_STREAM_ERROR_HINT, { anonymous: true })) {
      events.push(event.event);
    }
    expect(events[0]).toBe("meta");
    expect(events.at(-1)).toBe("error");
    expect(events).not.toContain("done");
  });
});
