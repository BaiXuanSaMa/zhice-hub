import { act, renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { useChatStream } from "@/hooks/use-chat-stream";

/**
 * 聊天流的竞态与中断语义（P0/P1 回归）。
 * 测试环境 __USE_MOCK__ 为 true，走 lib/mock.ts 的异步生成器（真实时序、可 abort）。
 */
describe("useChatStream", () => {
  it("正常流：meta → token → done，状态到 done 且答案完整", async () => {
    const { result } = renderHook(() => useChatStream({ anonymous: false }));
    await act(async () => {
      await result.current.send("省级竞赛二等奖加几分？", { sessionId: "sess-1" });
    });
    expect(result.current.status).toBe("done");
    expect(result.current.answer.length).toBeGreaterThan(0);
    expect(result.current.meta?.request_id).toBeTruthy();
  });

  it("并发守卫：第二条请求开始后，第一条的收尾不得把状态改回 idle", async () => {
    const { result } = renderHook(() => useChatStream({ anonymous: false }));
    await act(async () => {
      const first = result.current.send("第一个问题：素拓规则是什么？", { sessionId: null });
      // 不 await 第一条，直接发第二条（模拟用户连续发问）
      const second = result.current.send("第二个问题：省级竞赛二等奖加几分？", { sessionId: null });
      await Promise.all([first, second]);
    });
    await waitFor(() => expect(result.current.status).toBe("done"));
    // 第一条被 abort 后的 catch 不得把状态写回 idle / aborted
    expect(result.current.status).not.toBe("idle");
    expect(result.current.status).not.toBe("aborted");
  });

  it("stop() 把状态快照为 aborted，并保留已产出的半截答案", async () => {
    const { result } = renderHook(() => useChatStream({ anonymous: false }));
    let pending: Promise<void> | null = null;
    await act(async () => {
      pending = result.current.send("省级竞赛二等奖加几分？", { sessionId: null });
      // mock 流：meta(120ms) → trace*4(≈280ms) → token 开始；等 token 出了几段再停，
      // 这样才能验证"半截答案被保留"而不是"什么都没收到"。
      await new Promise((resolve) => setTimeout(resolve, 700));
      result.current.stop();
      await pending;
    });
    expect(result.current.status).toBe("aborted");
    expect(result.current.answer.length).toBeGreaterThan(0);
  });

  it("meta 回调带上 session_id，供多轮会话续接", async () => {
    const seen: Array<string | null> = [];
    const { result } = renderHook(() =>
      useChatStream({
        anonymous: false,
        onMeta: (meta) => seen.push(meta.session_id ?? null),
      }),
    );
    await act(async () => {
      await result.current.send("素拓规则是什么？", { sessionId: null });
    });
    expect(seen.length).toBe(1);
    expect(seen[0]).toBeTruthy();
  });

  it("匿名模式：session_id 为空（CR-08 不建服务端会话）", async () => {
    const seen: Array<string | null> = [];
    const { result } = renderHook(() =>
      useChatStream({ anonymous: true, onMeta: (meta) => seen.push(meta.session_id ?? null) }),
    );
    await act(async () => {
      await result.current.send("素拓规则是什么？", { sessionId: "sess-ignored" });
    });
    expect(seen[0]).toBeFalsy();
  });

  it("error 事件终止流：status=error 且带错误文案（CR-07 不补 done）", async () => {
    const { result } = renderHook(() => useChatStream({ anonymous: false }));
    await act(async () => {
      await result.current.send("触发错误", { sessionId: null });
    });
    expect(result.current.status).toBe("error");
    expect(result.current.error).toBeTruthy();
  });
});
