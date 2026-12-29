import { QueryClient } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import { createElement } from "react";
import type { ReactNode } from "react";
import { QueryClientProvider } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";

import { createQueryClient } from "@/providers/app-providers";
import { AuthProvider, useAuth } from "@/providers/auth-provider";
import { resetMockState } from "@/lib/mock";

function wrap(client: QueryClient) {
  return ({ children }: { children: ReactNode }) =>
    createElement(QueryClientProvider, { client }, createElement(AuthProvider, null, children));
}

/**
 * P0 回归：共享终端换账号必须清掉 Query 缓存。
 * 之前登录/登出都不 clear()，下一个账号在 gcTime 内会先看到上一个账号的成绩。
 */
describe("AuthProvider 清理 Query 缓存（共享终端不串号）", () => {
  it("登出会调用 cancelQueries + clear，缓存被清空", async () => {
    resetMockState();
    const client = createQueryClient();
    const cancelSpy = vi.spyOn(client, "cancelQueries");
    const clearSpy = vi.spyOn(client, "clear");
    const { result } = renderHook(() => useAuth(), { wrapper: wrap(client) });

    await waitFor(() => expect(result.current.status).toBe("anonymous"));

    // 先塞一条"上一个账号"的缓存
    client.setQueryData(["student", "profile", "old-user"], { name: "上一个账号" });
    expect(client.getQueryData(["student", "profile", "old-user"])).toBeTruthy();

    await act(async () => {
      await result.current.login({ role: "student", username: "9900000003", password: "demo123" });
    });
    expect(result.current.user?.student_id).toBe("9900000003");
    expect(clearSpy).toHaveBeenCalled();
    // 换账号后旧缓存必须消失
    expect(client.getQueryData(["student", "profile", "old-user"])).toBeUndefined();

    clearSpy.mockClear();
    await act(async () => {
      await result.current.logout();
    });
    expect(result.current.user).toBeNull();
    expect(cancelSpy).toHaveBeenCalled();
    expect(clearSpy).toHaveBeenCalled();
  });

  it("UNAUTHORIZED_EVENT 会触发 clearSession 并清缓存", async () => {
    resetMockState();
    const client = createQueryClient();
    const clearSpy = vi.spyOn(client, "clear");
    const { result } = renderHook(() => useAuth(), { wrapper: wrap(client) });
    await waitFor(() => expect(result.current.status).toBe("anonymous"));

    client.setQueryData(["student", "academic", "old"], { passed: 1 });
    act(() => {
      window.dispatchEvent(new CustomEvent("sutuo:unauthorized"));
    });
    expect(clearSpy).toHaveBeenCalled();
    expect(client.getQueryData(["student", "academic", "old"])).toBeUndefined();
  });

  it("QueryClient 设置了 gcTime: 60s（个人数据不在内存里长留）", () => {
    const client = createQueryClient();
    expect(client.getDefaultOptions().queries?.gcTime).toBe(60_000);
  });
});
