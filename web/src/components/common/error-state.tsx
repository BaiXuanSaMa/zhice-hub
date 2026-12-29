import { AlertTriangle, RotateCw } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { describeDetail, errorMessage, errorRequestId } from "@/lib/errors";

export interface ErrorStateProps {
  error: unknown;
  title?: string;
  onRetry?: () => void;
}

/**
 * 查询失败时的统一占位。
 *
 * 展示三样东西：可读文案、后端 detail（problems / warnings）、request_id。
 * request_id 是线上报障的唯一凭据——用户截图这一行，运维就能定位到具体请求。
 */
export function ErrorState({ error, title = "数据加载失败", onRetry }: ErrorStateProps) {
  const requestId = errorRequestId(error);
  const detail = describeDetail((error as { detail?: unknown } | null)?.detail);
  return (
    <Card className="flex flex-col items-start gap-3 border-danger/25 bg-danger-soft/40 p-5">
      <div className="flex items-center gap-2 text-danger">
        <AlertTriangle className="size-4" />
        <p className="font-serif text-sm font-semibold">{title}</p>
      </div>
      <p className="text-xs leading-relaxed text-ink-soft">{errorMessage(error)}</p>
      {detail ? (
        <pre className="max-h-40 w-full overflow-auto whitespace-pre-wrap rounded-lg border border-danger/20 bg-danger-soft/50 px-2.5 py-2 font-sans text-[11px] leading-relaxed text-ink-soft">
          {detail}
        </pre>
      ) : null}
      {requestId ? (
        <p className="font-mono text-[10px] text-muted">
          请求号 request_id：<span className="text-ink-soft">{requestId}</span>
          <span className="ml-1 font-sans">（报障时请附上）</span>
        </p>
      ) : null}
      {onRetry ? (
        <Button variant="outline" size="sm" onClick={onRetry}>
          <RotateCw className="size-3.5" />
          重试
        </Button>
      ) : null}
    </Card>
  );
}
