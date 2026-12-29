import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ErrorState } from "@/components/common/error-state";
import { ApiError, describeDetail, errorRequestId, errorToastExtras, parseErrorEnvelope } from "@/lib/errors";

describe("错误信封：detail 与 request_id 不再被丢弃", () => {
  it("parseErrorEnvelope 透传 detail（problems / warnings）与 request_id", () => {
    const error = parseErrorEnvelope(
      {
        error: {
          code: "VALIDATION_ERROR",
          message: "材料行校验未通过",
          request_id: "req-123",
          detail: { problems: ["缺少获奖证书", "分配比例合计不为 1"], warnings: ["学年待补"] },
        },
      },
      422,
    );
    expect(error).toBeInstanceOf(ApiError);
    expect(error?.requestId).toBe("req-123");
    expect(error?.status).toBe(422);
    expect(error?.detail).toEqual({
      problems: ["缺少获奖证书", "分配比例合计不为 1"],
      warnings: ["学年待补"],
    });
  });

  it("没有 detail 时保持 null，不制造噪音", () => {
    const error = parseErrorEnvelope(
      { error: { code: "FORBIDDEN", message: "无权访问", request_id: "req-403" } },
      403,
    );
    expect(error?.detail).toBeNull();
  });

  it("describeDetail 把数组/对象渲染成可读多行文本", () => {
    expect(describeDetail(null)).toBeNull();
    expect(describeDetail([])).toBeNull();
    expect(describeDetail(["a", "b"])).toBe("a\nb");
    expect(describeDetail({ problems: ["缺材料"] })).toBe("problems：缺材料");
  });

  it("errorRequestId / errorToastExtras 从异常取排障信息", () => {
    const error = new ApiError("INTERNAL", "服务异常", {
      status: 500,
      requestId: "req-500",
      detail: { problems: ["打分表缺失"] },
    });
    expect(errorRequestId(error)).toBe("req-500");
    const extras = errorToastExtras(error);
    expect(extras.requestId).toBe("req-500");
    expect(extras.detail).toBe("problems：打分表缺失");
    // 非 ApiError 不应抛错
    expect(errorRequestId(new Error("x"))).toBeNull();
    expect(errorToastExtras(new Error("x"))).toEqual({ requestId: null, detail: null });
  });

  it("ErrorState 渲染后端 detail 与 request_id（用户可截图报障）", () => {
    const error = new ApiError("INTERNAL", "服务端处理失败", {
      status: 500,
      requestId: "req-abc-999",
      detail: { problems: ["条款表 T3 缺失"] },
    });
    render(<ErrorState error={error} />);
    expect(screen.getByText("服务端处理失败")).toBeInTheDocument();
    expect(screen.getByText(/problems：条款表 T3 缺失/)).toBeInTheDocument();
    expect(screen.getByText(/req-abc-999/)).toBeInTheDocument();
  });

  it("ErrorState 在普通 Error（无 request_id）时不渲染请求号行", () => {
    render(<ErrorState error={new Error("未知错误")} />);
    expect(screen.getByText("未知错误")).toBeInTheDocument();
    expect(screen.queryByText(/request_id/)).not.toBeInTheDocument();
  });
});
