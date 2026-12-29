import { describe, expect, it } from "vitest";

import { createSSEParser } from "@/lib/sse";
import type { ChatStreamEvent } from "@/lib/types";

/**
 * 回归样例：2026-11-26 对真实后端 POST /api/chat/stream 抓取的事件流（离线模板作答）。
 * 覆盖：extra 字段（trace.ts / verify.intent / checked_numbers）、中文 token、
 * 以及 CR-07 固定顺序 meta → trace* → token* → citations → verify → done。
 */
const REAL_SSE = [
  'event: meta',
  'data: {"request_id": "c344ee3315f346aa", "run_id": "c344ee3315f346aa", "session_id": "fa8ccc23a4a0", "intent": "sutuo_calc", "intent_label": "素拓单项学分计算"}',
  '',
  'event: trace',
  'data: {"node": "意图路由", "detail": "→ 素拓单项学分计算（sutuo_calc），置信度 0.85", "ts": 1795703254.278}',
  '',
  'event: trace',
  'data: {"node": "工具调用", "detail": "调用 sutuo_calc → 1.5 学分", "ts": 1795703254.279}',
  '',
  'event: token',
  'data: {"text": "**学术科技与专业技能 › 一般性学科竞赛**\\n\\n本次可记 "}',
  '',
  'event: token',
  'data: {"text": "**1.5 学分**。"}',
  '',
  'event: citations',
  'data: {"items": [{"source": "01_素质拓展学分实施办法.md", "heading": "学术科技与专业技能", "clause": "附件1 表2", "score": 1.0, "snippet": "省级 · 第二顺位奖"}]}',
  '',
  'event: verify',
  'data: {"pass": true, "problems": [], "notes": [], "unsupported_numbers": ["0.75"], "unsupported_citations": [], "intent": "sutuo_calc", "checked_numbers": ["1.5", "0.75"], "enforced": false}',
  '',
  'event: done',
  'data: {"answer": "**学术科技与专业技能**\\n\\n本次可记 **1.5 学分**。", "tool_result": {"ok": true, "tool": "sutuo_calc"}, "suggested": ["我的素拓现在够了吗"], "used_llm": false, "reflect": {"pass": true, "problems": []}}',
  '',
  '',
].join("\n");

describe("真实后端 SSE 回归（CR-07）", () => {
  it("按固定顺序解析，且容忍新增字段", () => {
    const events: ChatStreamEvent[] = [];
    const parser = createSSEParser({ onEvent: (event) => events.push(event) });
    // 按任意 chunk 边界喂入，模拟网络分片
    for (let index = 0; index < REAL_SSE.length; index += 37) parser.push(REAL_SSE.slice(index, index + 37));

    expect(events.map((event) => event.event)).toEqual([
      "meta",
      "trace",
      "trace",
      "token",
      "token",
      "citations",
      "verify",
      "done",
    ]);
    expect(events[0]).toMatchObject({ event: "meta", data: { request_id: "c344ee3315f346aa", intent: "sutuo_calc" } });
    const done = events.at(-1);
    expect(done).toMatchObject({ event: "done", data: { used_llm: false } });
    const verify = events.find((event) => event.event === "verify");
    expect(verify).toMatchObject({ event: "verify", data: { pass: true } });
    expect(parser.terminated).toBe(true);
  });
});
