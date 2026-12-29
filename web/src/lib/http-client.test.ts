import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/**
 * 真实 HTTP 路径回归（非 mock）：CSRF 双提交、credentials、错误信封、401 广播。
 * 直接调用 `httpRequest`，绕过构建期 __USE_MOCK__ 开关（生产构建里也是这条路径）。
 */
import { httpRequest, UNAUTHORIZED_EVENT } from "@/lib/api";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
}

describe("httpRequest（真实 fetch 路径：CSRF / 信封 / 401）", () => {
  beforeEach(() => {
    document.cookie = "csrf_token=csrf-abc-123";
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    document.cookie = "csrf_token=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
  });

  it("POST 自动带 X-CSRF-Token 与 credentials: include", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({
        user_id: "u-1",
        role: "student",
        display_name: "示例学生03",
        college: "示例学院",
        scope: "本人",
        student_id: "9900000003",
        teacher_id: null,
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const user = await httpRequest<{ user_id: string }>("/auth/login", {
      method: "POST",
      body: { role: "student", username: "9900000003", password: "demo123" },
    });
    expect(user.user_id).toBe("u-1");
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/api/auth/login");
    expect(init.method).toBe("POST");
    expect(init.credentials).toBe("include");
    const headers = init.headers as Record<string, string>;
    expect(headers["X-CSRF-Token"]).toBe("csrf-abc-123");
    expect(headers["Content-Type"]).toBe("application/json");
  });

  it("非 2xx 解析统一错误信封（code/message/request_id）", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        jsonResponse(
          { error: { code: "FORBIDDEN", message: "无权查看其他教师的工作量", request_id: "req-403" } },
          403,
        ),
      ),
    );
    await expect(
      httpRequest("/teacher/workload", { query: { year: 2024, teacher_id: "T9900003" } }),
    ).rejects.toMatchObject({
      name: "ApiError",
      code: "FORBIDDEN",
      status: 403,
      requestId: "req-403",
    });
  });

  it("401 广播 sutuo:unauthorized，AuthProvider 据此清理会话", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        jsonResponse({ error: { code: "AUTH_REQUIRED", message: "请先登录", request_id: "req-401" } }, 401),
      ),
    );
    const listener = vi.fn();
    window.addEventListener(UNAUTHORIZED_EVENT, listener);
    await expect(httpRequest("/auth/me")).rejects.toMatchObject({ code: "AUTH_REQUIRED", status: 401 });
    expect(listener).toHaveBeenCalledTimes(1);
    window.removeEventListener(UNAUTHORIZED_EVENT, listener);
  });

  // 后端契约（2026-12 修复）：会话过期不再静默降级成匿名，而是返回 401 AUTH_EXPIRED。
  // 前端按 HTTP 状态码广播（不依赖具体 code 字符串），所以换 code 也必须能识别。
  // 这条用例钉住"新增的错误码不会让用户卡在 401 页面"。
  it("会话过期返回 AUTH_EXPIRED 时同样广播并清理登录态", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        jsonResponse(
          { error: { code: "AUTH_EXPIRED", message: "登录已过期，请重新登录", request_id: "req-expired" } },
          401,
        ),
      ),
    );
    const listener = vi.fn();
    window.addEventListener(UNAUTHORIZED_EVENT, listener);
    await expect(httpRequest("/auth/me")).rejects.toMatchObject({
      code: "AUTH_EXPIRED",
      status: 401,
      requestId: "req-expired",
    });
    expect(listener).toHaveBeenCalledTimes(1);
    window.removeEventListener(UNAUTHORIZED_EVENT, listener);
  });
});
