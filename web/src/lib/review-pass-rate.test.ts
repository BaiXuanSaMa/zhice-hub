import { describe, expect, it } from "vitest";

import { formatRatio } from "@/lib/format";
import { REVIEW_BATCH } from "@/lib/mock-data";

/**
 * 契约对齐：/api/teacher/review 的 batch.pass_rate 是 0~1 比例（W2 同一批交付）。
 * 前端必须 ×100 显示；这里锁住"口径不跑偏"这件事。
 */
describe("材料初审 pass_rate 口径（比例 0~1）", () => {
  it("mock 契约值与后端一致：0~1 比例，不是百分数", () => {
    expect(REVIEW_BATCH.pass_rate).toBeGreaterThanOrEqual(0);
    expect(REVIEW_BATCH.pass_rate).toBeLessThanOrEqual(1);
  });

  it("0.5 的通过率显示为 50%", () => {
    expect(formatRatio(REVIEW_BATCH.pass_rate, 1)).toBe("50.0%");
  });

  it("1/3 的通过率显示为 33.3%（对应后端 0.333）", () => {
    expect(formatRatio(0.333, 1)).toBe("33.3%");
  });

  it("全通过 / 全退回的边界", () => {
    expect(formatRatio(1, 1)).toBe("100.0%");
    expect(formatRatio(0, 1)).toBe("0.0%");
  });

  it("缺失值不显示成 0%", () => {
    expect(formatRatio(null, 1)).toBe("—");
    expect(formatRatio(undefined, 1)).toBe("—");
  });
});
