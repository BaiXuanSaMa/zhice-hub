import { describe, expect, it } from "vitest";

import { academicModuleSchema, academicProgressSchema, sutuoModuleSchema } from "@/lib/schemas";
import { ACADEMIC_RESPONSE, STUDENT_PROFILE, SUTUO_RESPONSE } from "@/lib/mock-data";

/**
 * 契约对齐（W2 同一批交付）：academic.modules[].gap 是 number | null。
 * 背景：curriculum_ds.json 的模块 required 是占位估算值（verified=false），
 * 旧实现无脑算 gap=required-earned，学生看到的"缺口 12 学分"其实是噪声。
 * 现在未核实模块下发 null。关键语义：null ≠ 0（0 表示已补齐）。
 */
describe("academic module gap 可为 null（未核实模块）", () => {
  it("接受 gap=null 且不抛错，并保留 verified=false", () => {
    const parsed = academicModuleSchema.parse({
      module: "practice",
      name: "集中实践环节",
      earned: 13,
      reference: 36,
      gap: null,
      verified: false,
    }) as Record<string, unknown>;
    expect(parsed.gap).toBeNull();
    expect(parsed.verified).toBe(false);
  });

  it("仍接受数字 gap（已核实模块）", () => {
    const parsed = academicModuleSchema.parse({
      module: "sutuo",
      name: "素质拓展",
      earned: 0,
      reference: 4,
      gap: 4,
      verified: true,
    }) as Record<string, unknown>;
    expect(parsed.gap).toBe(4);
  });

  it("null 与 0 语义不同：0 是已补齐，null 是未核实", () => {
    const base = { module: "m", name: "模块", earned: 5, reference: 5, verified: false };
    const nullGap = academicModuleSchema.parse({ ...base, gap: null }) as { gap: number | null };
    const zeroGap = academicModuleSchema.parse({ ...base, gap: 0 }) as { gap: number | null };
    expect(nullGap.gap).toBeNull();
    expect(zeroGap.gap).toBe(0);
    expect(nullGap.gap).not.toBe(zeroGap.gap);
  });

  it("mock 的 academic 数据整体能过 schema（含多处 gap=null）", () => {
    expect(() => academicProgressSchema.parse(STUDENT_PROFILE.academic)).not.toThrow();
    const nulls = STUDENT_PROFILE.academic.modules.filter((m) => m.gap === null);
    expect(nulls.length).toBeGreaterThan(0);
  });

  it("素拓模块 gap 不受影响：仍是必填数字，null 会被拒绝", () => {
    const sutuoModule = { module: "m", name: "模块", earned: 1, required: 4, suggested: 4, count: 1, gap: 3, passed: false };
    expect(() => sutuoModuleSchema.parse(sutuoModule)).not.toThrow();
    expect(() => sutuoModuleSchema.parse({ ...sutuoModule, gap: null })).toThrow();
    // 真实素拓数据所有 gap 都是数字
    for (const module of SUTUO_RESPONSE.diagnosis.modules) {
      expect(typeof module.gap).toBe("number");
    }
  });

  it("ACADEMIC_RESPONSE 整体可解析（回归：不会因 gap 为 null 白屏）", () => {
    expect(() => academicProgressSchema.parse(ACADEMIC_RESPONSE.progress)).not.toThrow();
  });
});
