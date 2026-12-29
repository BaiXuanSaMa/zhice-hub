/**
 * 聊天流 hook（CR-07）：把 SSE 事件序列收敛成页面状态。
 *
 * - 真实后端：lib/sse.ts 的 openChatStream（fetch + ReadableStream，POST）
 * - 离线 fallback：VITE_USE_MOCK=1 时消费 lib/mock.ts 的异步生成器
 * - 事件顺序 meta → trace* → token* → citations → verify → done；error 任意点终止、不补 done
 * - 未登录（anonymous）时不带 session_id，由后端按 CR-08 白名单处理个人数据意图
 * - 主动 stop() 快照成 status='aborted'（半截答案有标记、可重试），不再静默回 idle
 * - 并发保护：AbortController 身份守卫，旧请求的回调不会覆盖新请求的状态
 */
import { useCallback, useEffect, useRef, useState } from "react";

import { errorMessage, isAbortError } from "@/lib/errors";
import { openChatStream } from "@/lib/sse";
import type {
  ChatStreamEvent,
  Citation,
  ReflectResult,
  SSEMetaData,
  TraceStep,
  VerifyResult,
} from "@/lib/types";

export type ChatStatus = "idle" | "connecting" | "streaming" | "done" | "aborted" | "error";

export interface ChatStreamState {
  status: ChatStatus;
  answer: string;
  citations: Citation[];
  trace: TraceStep[];
  verify: VerifyResult | null;
  reflect: ReflectResult | null;
  meta: SSEMetaData | null;
  suggested: string[];
  usedLlm: boolean;
  requestId: string | null;
  error: string | null;
}

const INITIAL_STATE: ChatStreamState = {
  status: "idle",
  answer: "",
  citations: [],
  trace: [],
  verify: null,
  reflect: null,
  meta: null,
  suggested: [],
  usedLlm: false,
  requestId: null,
  error: null,
};

export interface SendOptions {
  sessionId?: string | null;
}

export interface UseChatStreamOptions {
  /** 匿名模式：不传 session_id（CR-08）。 */
  anonymous?: boolean;
  /** 收到 meta 事件（含后端分配的 session_id）时回调，供多轮会话续接。 */
  onMeta?: (meta: SSEMetaData) => void;
}

export function useChatStream(options: UseChatStreamOptions = {}) {
  const anonymousRef = useRef(Boolean(options.anonymous));
  anonymousRef.current = Boolean(options.anonymous);
  const onMetaRef = useRef(options.onMeta);
  onMetaRef.current = options.onMeta;

  const [state, setState] = useState<ChatStreamState>(INITIAL_STATE);
  const controllerRef = useRef<AbortController | null>(null);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      controllerRef.current?.abort();
    };
  }, []);

  /**
   * 竞态守卫：只有"当前"controller 才能改状态。
   * 否则发第二条问题后，第一条的 catch/finally 会把界面改回 idle/error。
   */
  const patch = useCallback(
    (controller: AbortController | null, updater: (previous: ChatStreamState) => ChatStreamState) => {
      if (!mountedRef.current) return;
      if (controller !== null && controllerRef.current !== controller) return;
      setState(updater);
    },
    [],
  );

  const reset = useCallback(() => {
    controllerRef.current?.abort();
    controllerRef.current = null;
    setState(INITIAL_STATE);
  }, []);

  /**
   * 停止生成：把当前半截答案快照成 done + aborted，UI 才能显示「已停止生成」并给重试按钮。
   * 注意这里必须先置空 controllerRef，abort 触发的 catch 就不会再改写状态。
   */
  const stop = useCallback(() => {
    const controller = controllerRef.current;
    controllerRef.current = null;
    controller?.abort();
    if (!mountedRef.current) return;
    setState((previous) =>
      previous.status === "connecting" || previous.status === "streaming"
        ? { ...previous, status: "aborted" }
        : previous,
    );
  }, []);

  const handleEvent = useCallback(
    (controller: AbortController, event: ChatStreamEvent) => {
      if (event.event === "meta") onMetaRef.current?.(event.data);
      patch(controller, (previous) => {
        switch (event.event) {
          case "meta":
            return { ...previous, status: "streaming", meta: event.data, requestId: event.data.request_id };
          case "trace":
            return { ...previous, trace: [...previous.trace, event.data] };
          case "token":
            return { ...previous, status: "streaming", answer: previous.answer + event.data.text };
          case "citations":
            return { ...previous, citations: event.data.items };
          case "verify":
            return { ...previous, verify: event.data };
          case "done":
            return {
              ...previous,
              status: "done",
              answer: event.data.answer,
              suggested: event.data.suggested,
              usedLlm: event.data.used_llm,
              reflect: event.data.reflect,
            };
          case "error":
            return { ...previous, status: "error", error: event.data.message, requestId: event.data.request_id };
          default:
            return previous;
        }
      });
    },
    [patch],
  );

  const send = useCallback(
    async (message: string, sendOptions: SendOptions = {}) => {
      const trimmed = message.trim();
      if (!trimmed) return;
      controllerRef.current?.abort();
      const controller = new AbortController();
      controllerRef.current = controller;

      setState({ ...INITIAL_STATE, status: "connecting" });
      const anonymous = anonymousRef.current;

      try {
        if (__USE_MOCK__) {
          const { mockChatStream } = await import("@/lib/mock"); // 仅 mock 构建保留
          for await (const event of mockChatStream(trimmed, { anonymous, signal: controller.signal })) {
            if (controllerRef.current !== controller) return;
            handleEvent(controller, event);
          }
        } else {
          await openChatStream(
            { message: trimmed, session_id: anonymous ? null : sendOptions.sessionId ?? null },
            {
              signal: controller.signal,
              onEvent: (event) => handleEvent(controller, event),
              onProtocolError: (messageText) => {
                if (import.meta.env.DEV) console.warn("[sse]", messageText);
              },
            },
          );
        }
        patch(controller, (previous) =>
          previous.status === "connecting" || previous.status === "streaming"
            ? { ...previous, status: "done" }
            : previous,
        );
      } catch (error) {
        // 旧请求（已被新请求取代或已 stop）的异常一律丢弃，不得改写当前状态
        if (controllerRef.current !== controller) return;
        if (isAbortError(error)) {
          patch(controller, (previous) =>
            previous.status === "connecting" || previous.status === "streaming"
              ? { ...previous, status: "aborted" }
              : previous,
          );
        } else {
          patch(controller, (previous) => ({ ...previous, status: "error", error: errorMessage(error) }));
        }
      } finally {
        if (controllerRef.current === controller) controllerRef.current = null;
      }
    },
    [handleEvent, patch],
  );

  // 注意：不要在这里导出 mock 专用字符串（如"触发错误"）。该字段无人消费，
  // 却会被打进生产 bundle，让"离线 fallback"的痕迹泄漏到正式产物里。
  return { ...state, send, stop, reset };
}
