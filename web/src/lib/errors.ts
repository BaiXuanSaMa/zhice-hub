import type { ApiErrorEnvelope } from "./types";

/**
 * 统一 API 错误：错误码/消息/HTTP 状态/request_id（契约 §0、N-06）。
 *
 * `detail` 保留后端信封里除 message 之外的结构化信息（problems / warnings /
 * 字段级校验错误等）。旧实现把它整体丢掉，导致"为什么失败"无从排查；
 * 线上报障靠 request_id + detail 才能定位。
 */
export class ApiError extends Error {
  readonly code: string;
  readonly status: number;
  readonly requestId: string | null;
  readonly detail: unknown;

  constructor(
    code: string,
    message: string,
    options: { status?: number; requestId?: string | null; detail?: unknown } = {},
  ) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.status = options.status ?? 0;
    this.requestId = options.requestId ?? null;
    this.detail = options.detail ?? null;
  }
}

export function isApiError(error: unknown): error is ApiError {
  return error instanceof ApiError;
}

export function isAbortError(error: unknown): boolean {
  return (
    (error instanceof DOMException && error.name === "AbortError") ||
    (error instanceof Error && error.name === "AbortError")
  );
}

/** 解析统一错误信封；不是信封时返回 null。 */
export function parseErrorEnvelope(payload: unknown, status = 0): ApiError | null {
  if (!payload || typeof payload !== "object") return null;
  const envelope = payload as Partial<ApiErrorEnvelope>;
  const error = envelope.error;
  if (!error || typeof error.message !== "string") return null;
  // 透传 detail（后端 problems / warnings / 字段错误）；没有就不加噪音
  const detail = (error as { detail?: unknown }).detail;
  return new ApiError(typeof error.code === "string" ? error.code : "INTERNAL", error.message, {
    status,
    requestId: error.request_id ?? null,
    detail: detail ?? null,
  });
}

/** 从任意异常里取出 request_id（排障用；非 ApiError 返回 null）。 */
export function errorRequestId(error: unknown): string | null {
  return error instanceof ApiError ? error.requestId : null;
}

/**
 * 把 detail 渲染成可读的多行文本（problems / warnings / 字符串数组 / 对象）。
 * 只在有内容时返回，避免在界面上显示 "null"。
 */
export function describeDetail(detail: unknown): string | null {
  if (detail === null || detail === undefined) return null;
  const collect = (value: unknown): string[] => {
    if (typeof value === "string") return value.trim() ? [value] : [];
    if (Array.isArray(value)) return value.flatMap(collect);
    if (value && typeof value === "object") {
      return Object.entries(value as Record<string, unknown>).flatMap(([key, item]) => {
        const lines = collect(item);
        return lines.length > 0 ? [key + "：" + lines.join("；")] : [];
      });
    }
    if (typeof value === "number" || typeof value === "boolean") return [String(value)];
    return [];
  };
  const collected = collect(detail);
  return collected.length > 0 ? collected.join(String.fromCharCode(10)) : null;
}

/** 把任意异常转成可展示文案。 */
export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) return error.message;
  return "未知错误";
}

/**
 * 错误 toast 的补充字段：request_id 与 detail。
 * 用法：toast({ title: "导出失败", description: errorMessage(e), variant: "error", ...errorToastExtras(e) })
 */
export function errorToastExtras(error: unknown): { requestId: string | null; detail: string | null } {
  return {
    requestId: errorRequestId(error),
    detail: describeDetail((error as { detail?: unknown } | null)?.detail),
  };
}
