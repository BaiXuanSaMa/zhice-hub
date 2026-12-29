import { describe, expect, it } from "vitest";

import {
  formatCny,
  formatDate,
  formatDateTime,
  formatLatency,
  formatNumber,
  formatPercentValue,
  formatPoints,
  formatRatio,
  truncate,
} from "@/lib/format";

describe("format", () => {
  it("数字与分值保留必要小数", () => {
    expect(formatNumber(4995)).toBe("4,995");
    expect(formatNumber(0.12345, 2)).toBe("0.12");
    expect(formatPoints(10)).toBe("10");
    expect(formatPoints(10.5)).toBe("10.5");
    expect(formatPoints(10.25)).toBe("10.25");
  });

  it("延迟、金额格式", () => {
    expect(formatLatency(820)).toBe("820 ms");
    expect(formatLatency(2450)).toBe("2.45 s");
    expect(formatCny(0.012, 4)).toContain("0.012");
    expect(formatCny(36.8)).toContain("36.80");
  });

  it("非法时间返回占位符（N-05：ISO-8601 字符串本地化展示）", () => {
    expect(formatDate(null)).toBe("—");
    expect(formatDate("not-a-date")).toBe("—");
    expect(formatDate("2026-11-25T09:58:00Z")).not.toBe("—");
  });

  it("超长文本截断", () => {
    expect(truncate("一二三四五六七八九十", 5)).toBe("一二三四五…");
    expect(truncate("短文本", 5)).toBe("短文本");
  });
});

describe("formatRatio vs formatPercentValue（口径不能混用）", () => {
  it("formatRatio 把 0~1 比例乘 100", () => {
    expect(formatRatio(0.877, 1)).toBe("87.7%");
    expect(formatRatio(0.5, 0)).toBe("50%");
    expect(formatRatio(1, 0)).toBe("100%");
    expect(formatRatio(0, 0)).toBe("0%");
    // 后端 pass_rate 已改为 0~1 比例（0.333），前端必须乘 100
    expect(formatRatio(0.333, 1)).toBe("33.3%");
  });

  it("formatPercentValue 原样加 %（后端已是百分数口径）", () => {
    expect(formatPercentValue(50, 0)).toBe("50%");
    expect(formatPercentValue(87.65, 1)).toBe("87.7%");
    expect(formatPercentValue(0, 0)).toBe("0%");
  });

  it("两种口径对同一数值输出必须不同（防止再次混用）", () => {
    expect(formatRatio(0.5, 0)).not.toBe(formatPercentValue(0.5, 0));
    expect(formatRatio(50, 0)).toBe("5,000%");
    expect(formatPercentValue(50, 0)).toBe("50%");
  });

  it("null / undefined / NaN 统一返回占位符", () => {
    expect(formatRatio(null)).toBe("—");
    expect(formatRatio(undefined)).toBe("—");
    expect(formatRatio(Number.NaN)).toBe("—");
    expect(formatPercentValue(null)).toBe("—");
    expect(formatPercentValue(Number.NaN)).toBe("—");
  });
});

describe("legacy 时间字符串解析（Safari 兼容）", () => {
  it("空格分隔的 YYYY-MM-DD HH:MM:SS 能解析（不再返回占位符）", () => {
    const legacy = "2026-11-26 14:30:00";
    expect(formatDate(legacy)).not.toBe("—");
    expect(formatDateTime(legacy)).not.toBe("—");
  });

  it("legacy 与 ISO 的 T 分隔写法解析出同一时刻", () => {
    const legacy = formatDateTime("2026-11-26 14:30:00");
    const iso = formatDateTime("2026-11-26T14:30:00");
    expect(legacy).toBe(iso);
  });

  it("纯日期 YYYY-MM-DD 也能解析", () => {
    expect(formatDate("2026-11-26")).not.toBe("—");
  });

  it("带毫秒与时区的 legacy 写法仍按本地时间解释", () => {
    expect(formatDateTime("2026-11-26 14:30:00.123")).not.toBe("—");
  });

  it("彻底非法的输入仍然返回占位符", () => {
    expect(formatDate("")).toBe("—");
    expect(formatDate("2026/13/45 99:99")).toBe("—");
  });
});
