import { AlertOctagon, Home, RotateCw } from "lucide-react";
import { isRouteErrorResponse, useRouteError } from "react-router-dom";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { errorMessage, isApiError } from "@/lib/errors";

/**
 * 路由级错误边界（中文）。
 *
 * 没有 errorElement 时，任何组件抛错都会被 React Router 换成整页英文堆栈，
 * 用户看不懂、运维拿不到 request_id。这里统一成：中文提示 + 回工作台 + 请求号。
 */
export function RouteErrorBoundary() {
  const error = useRouteError();
  const requestId = isApiError(error) ? error.requestId : null;
  const message = isRouteErrorResponse(error)
    ? error.status + " " + (error.statusText || "路由请求失败")
    : errorMessage(error);

  return (
    <div className="flex min-h-[60vh] items-center justify-center px-4 py-10">
      <Card className="w-full max-w-lg p-6 sm:p-8">
        <span className="flex size-12 items-center justify-center rounded-2xl bg-danger-soft text-danger">
          <AlertOctagon className="size-6" />
        </span>
        <h1 className="mt-4 font-serif text-xl font-semibold text-ink">页面出了点问题</h1>
        <p className="mt-2 text-sm leading-relaxed text-muted">
          这一步操作没有完成，可以先回到工作台重试；如果反复出现，请把下面的请求号发给管理员。
        </p>
        <p className="mt-3 rounded-lg border border-line/70 bg-surface-2/50 px-3 py-2 font-mono text-[11px] leading-relaxed text-ink-soft">
          {message}
        </p>
        {requestId ? (
          <p className="mt-2 font-mono text-[11px] text-muted">
            请求号 request_id：<span className="text-ink-soft select-all">{requestId}</span>
          </p>
        ) : null}
        <div className="mt-5 flex flex-wrap gap-2">
          <Button variant="primary" onClick={() => window.location.reload()}>
            <RotateCw className="size-4" />
            刷新重试
          </Button>
          <Button asChild variant="outline">
            <a href="/">
              <Home className="size-4" />
              回到工作台
            </a>
          </Button>
        </div>
      </Card>
    </div>
  );
}
