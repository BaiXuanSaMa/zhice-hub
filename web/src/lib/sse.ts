/**
 * POST SSE 客户端骨架（契约 §4.2 + CR-07）。
 *
 * 为什么不用 EventSource：契约要求 POST + JSON body + CSRF 头 + credentials，
 * EventSource 只支持 GET 且不能带自定义头，因此用 fetch + ReadableStream 手写解析。
 *
 * 本文件在 D1 只做骨架，D2 在此之上接真实后端；已按 CR-07 落实：
 * 1. 事件顺序约定 meta → trace* → token* → citations → verify → done（顺序由服务端保证，
 *    客户端只负责解析与转发；hook 里按顺序渲染）。
 * 2. `error` 可在任意点出现并终止连接，之后到达的事件一律丢弃；`done` 之后同理。
 * 3. meta / error 事件含 request_id，透传给上层用于排障。
 * 4. 服务端每 15s 发 SSE 注释 `: ping`，解析器跳过注释行（不产生事件、不破坏缓冲）。
 * 5. 客户端 abort（AbortSignal）即断开 fetch 与读流。
 */

import { API_BASE } from "./api";
import { ApiError, isAbortError, parseErrorEnvelope } from "./errors";
import type { ChatRequest, ChatStreamEvent } from "./types";
import { readCookie } from "./utils";

/** CR-07 约定的事件阶段顺序（骨架常量，供上层展示/校验用）。 */
export const SSE_PHASE_ORDER = ["meta", "trace", "token", "citations", "verify", "done"] as const;

const TERMINAL_EVENTS = new Set(["done", "error"]);

export interface SSEParser {
  /** 喂入一段文本（可能在任何字节/行边界被切开）。 */
  push(chunk: string): void;
  /** 流结束时冲刷残余缓冲。 */
  flush(): void;
  readonly terminated: boolean;
}

export interface SSEParserOptions {
  onEvent: (event: ChatStreamEvent) => void;
  onProtocolError?: (message: string) => void;
}

function asRecord(value: unknown): Record<string, unknown> | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  return value as Record<string, unknown>;
}

function toStreamEvent(name: string, data: unknown): ChatStreamEvent | null {
  const record = asRecord(data);
  if (!record) return null;
  switch (name) {
    case "meta":
      if (typeof record.request_id !== "string") return null;
      return { event: "meta", data: data as ChatStreamEvent extends { event: "meta"; data: infer D } ? D : never };
    case "trace":
      if (typeof record.node !== "string") return null;
      return { event: "trace", data: data as never };
    case "token":
      if (typeof record.text !== "string") return null;
      return { event: "token", data: data as never };
    case "citations":
      if (!Array.isArray(record.items)) return null;
      return { event: "citations", data: data as never };
    case "verify":
      if (typeof record.pass !== "boolean") return null;
      return { event: "verify", data: data as never };
    case "done":
      return { event: "done", data: data as never };
    case "error":
      if (typeof record.message !== "string") return null;
      return { event: "error", data: data as never };
    default:
      return null;
  }
}

/** 创建增量 SSE 解析器：调用方按 chunk 喂入，事件通过 onEvent 回调。 */
export function createSSEParser(options: SSEParserOptions): SSEParser {
  const { onEvent, onProtocolError } = options;
  let buffer = "";
  let terminated = false;

  const dispatch = (frame: string): void => {
    if (terminated) return;
    const dataLines: string[] = [];
    let eventName = "message";

    for (const line of frame.split("\n")) {
      if (line === "" || line.startsWith(":")) continue; // 心跳 `: ping` 与注释
      const colon = line.indexOf(":");
      const field = colon === -1 ? line : line.slice(0, colon);
      let value = colon === -1 ? "" : line.slice(colon + 1);
      if (value.startsWith(" ")) value = value.slice(1);
      if (field === "event") eventName = value;
      else if (field === "data") dataLines.push(value);
      // id / retry 字段按 SSE 规范可忽略
    }

    if (dataLines.length === 0) return;
    if (!SSE_PHASE_ORDER.includes(eventName as (typeof SSE_PHASE_ORDER)[number]) && eventName !== "error") {
      onProtocolError?.(`未知 SSE 事件 ${eventName}`);
      return;
    }

    let payload: unknown;
    try {
      payload = JSON.parse(dataLines.join("\n"));
    } catch {
      onProtocolError?.(`SSE 事件 ${eventName} 的 data 不是合法 JSON`);
      return;
    }

    const event = toStreamEvent(eventName, payload);
    if (!event) {
      onProtocolError?.(`SSE 事件 ${eventName} 的数据形状不符`);
      return;
    }

    if (TERMINAL_EVENTS.has(eventName)) terminated = true;
    onEvent(event);
  };

  return {
    get terminated() {
      return terminated;
    },
    push(chunk: string): void {
      buffer += chunk;
      // 统一 CRLF/CR，但保留结尾单独的 \r，防止 \r\n 被 chunk 边界切开后误判为空行
      if (buffer.endsWith("\r")) {
        buffer = normalizeNewlines(buffer.slice(0, -1)) + "\r";
      } else {
        buffer = normalizeNewlines(buffer);
      }
      let separator = buffer.indexOf("\n\n");
      while (separator !== -1) {
        const frame = buffer.slice(0, separator);
        buffer = buffer.slice(separator + 2);
        dispatch(frame);
        separator = buffer.indexOf("\n\n");
      }
    },
    flush(): void {
      if (buffer.trim() !== "") {
        const frame = buffer;
        buffer = "";
        dispatch(frame);
      }
    },
  };
}

function normalizeNewlines(text: string): string {
  return text.replace(/\r\n/g, "\n").replace(/\r/g, "\n");
}

/** 读取 ReadableStream 并喂给解析器；abort 时停止读取。 */
export async function consumeSSEStream(
  stream: ReadableStream<Uint8Array>,
  parser: SSEParser,
  signal?: AbortSignal,
): Promise<void> {
  const reader = stream.getReader();
  const decoder = new TextDecoder();
  try {
    for (;;) {
      if (signal?.aborted) throw new DOMException("Aborted", "AbortError");
      const { done, value } = await reader.read();
      if (done) break;
      parser.push(decoder.decode(value, { stream: true }));
    }
    parser.push(decoder.decode());
    parser.flush();
  } finally {
    reader.releaseLock();
  }
}

export interface OpenChatStreamOptions {
  apiBase?: string;
  signal?: AbortSignal;
  onEvent: (event: ChatStreamEvent) => void;
  onProtocolError?: (message: string) => void;
}

/** POST /api/chat/stream 并消费事件流；错误统一抛 ApiError（abort 抛 AbortError）。 */
export async function openChatStream(
  body: ChatRequest,
  options: OpenChatStreamOptions,
): Promise<void> {
  // 统一用 lib/api.ts 的 API_BASE：两处各解析一次 env，曾出现尾斜杠/前缀不一致导致 404
  const base = (options.apiBase ?? API_BASE).replace(/\/$/, "");
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    Accept: "text/event-stream",
  };
  const csrf = readCookie("csrf_token");
  if (csrf) headers["X-CSRF-Token"] = csrf;

  let response: Response;
  try {
    response = await fetch(`${base}/chat/stream`, {
      method: "POST",
      headers,
      credentials: "include",
      body: JSON.stringify(body),
      signal: options.signal,
    });
  } catch (error) {
    if (isAbortError(error)) throw error;
    throw new ApiError("INTERNAL", "无法连接后端，请确认服务已启动", { status: 0 });
  }

  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    const envelope = parseErrorEnvelope(payload, response.status);
    if (envelope) throw envelope;
    throw new ApiError("INTERNAL", `流式请求失败（HTTP ${response.status}）`, {
      status: response.status,
    });
  }

  if (!response.body) {
    throw new ApiError("INTERNAL", "后端未返回可读事件流");
  }

  const parser = createSSEParser({
    onEvent: options.onEvent,
    onProtocolError: options.onProtocolError,
  });
  await consumeSSEStream(response.body, parser, options.signal);
}
