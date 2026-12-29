import { describe, expect, it } from "vitest";

import { createSSEParser } from "@/lib/sse";
import type { ChatStreamEvent } from "@/lib/types";

function collect() {
  const events: ChatStreamEvent[] = [];
  const protocolErrors: string[] = [];
  const parser = createSSEParser({
    onEvent: (event) => events.push(event),
    onProtocolError: (message) => protocolErrors.push(message),
  });
  return { events, protocolErrors, parser };
}

const META = 'event: meta\ndata: {"request_id":"req-1","run_id":"run-1","session_id":"s-1","intent":"sutuo_calc","intent_label":"素拓计分"}\n\n';
const TRACE = 'event: trace\ndata: {"node":"router","detail":"命中素拓计分"}\n\n';
const TOKEN = 'event: token\ndata: {"text":"省级"}\n\n';
const CITATIONS = 'event: citations\ndata: {"items":[{"source":"data/docs/a.md","clause":"第三条"}]}\n\n';
const VERIFY =
  'event: verify\ndata: {"pass":true,"problems":[],"notes":[],"unsupported_numbers":[],"unsupported_citations":[]}\n\n';
const DONE =
  'event: done\ndata: {"answer":"省级二等奖计 10 分","tool_result":{},"suggested":[],"used_llm":true,"reflect":{"pass":true,"problems":[]}}\n\n';

describe("createSSEParser（CR-07 SSE 骨架）", () => {
  it("按 meta → trace → token → citations → verify → done 顺序解析，且能跨 chunk 边界", () => {
    const { events, parser } = collect();
    const stream = `: ping\n\n${META}${TRACE}${TOKEN}${CITATIONS}${VERIFY}${DONE}`;
    // 每次喂 7 个字符，覆盖事件名/data/换行被切开的场景
    for (let index = 0; index < stream.length; index += 7) {
      parser.push(stream.slice(index, index + 7));
    }
    expect(events.map((event) => event.event)).toEqual([
      "meta",
      "trace",
      "token",
      "citations",
      "verify",
      "done",
    ]);
    expect(events[0]).toMatchObject({ event: "meta", data: { request_id: "req-1" } });
    expect(events[2]).toMatchObject({ event: "token", data: { text: "省级" } });
    expect(parser.terminated).toBe(true);
  });

  it("兼容 CRLF 分帧与心跳注释", () => {
    const { events, parser } = collect();
    const stream = `: ping\r\n\r\n${META.replace(/\n/g, "\r\n")}${DONE.replace(/\n/g, "\r\n")}`;
    for (const chunk of stream.match(/.{1,5}/gs) ?? []) parser.push(chunk);
    expect(events.map((event) => event.event)).toEqual(["meta", "done"]);
  });

  it("error 可在任意点出现并终止连接，之后事件被丢弃（不会补 done）", () => {
    const { events, parser } = collect();
    const errorFrame =
      'event: error\ndata: {"code":"LLM_UNAVAILABLE","message":"模型不可用","request_id":"req-err"}\n\n';
    parser.push(META + TRACE + errorFrame + DONE);
    expect(events.map((event) => event.event)).toEqual(["meta", "trace", "error"]);
    expect(events[2]).toMatchObject({ event: "error", data: { code: "LLM_UNAVAILABLE", request_id: "req-err" } });
    expect(parser.terminated).toBe(true);
  });

  it("非法 JSON 触发 onProtocolError 且不产生事件", () => {
    const { events, protocolErrors, parser } = collect();
    parser.push("event: token\ndata: {not-json}\n\n");
    expect(events).toHaveLength(0);
    expect(protocolErrors).toHaveLength(1);
  });

  it("flush 处理缺少结尾空行的最后一帧", () => {
    const { events, parser } = collect();
    parser.push('event: token\ndata: {"text":"尾帧"}');
    expect(events).toHaveLength(0);
    parser.flush();
    expect(events).toHaveLength(1);
    expect(events[0]).toMatchObject({ event: "token", data: { text: "尾帧" } });
  });
});
