import type { ComponentProps } from "react";

import { cn } from "@/lib/utils";

export interface ProgressProps extends ComponentProps<"div"> {
  value: number;
  max?: number;
  tone?: "teal" | "brand" | "amber" | "danger";
}

export function Progress({ value, max = 100, tone = "teal", className, ...props }: ProgressProps) {
  const ratio = max <= 0 ? 0 : Math.min(1, Math.max(0, value / max));
  const toneClass =
    tone === "brand" ? "bg-brand" : tone === "amber" ? "bg-amber" : tone === "danger" ? "bg-danger" : "bg-teal";
  return (
    <div
      role="progressbar"
      aria-valuenow={Math.round(value)}
      aria-valuemin={0}
      aria-valuemax={max}
      className={cn("h-2 w-full overflow-hidden rounded-pill bg-surface-2", className)}
      {...props}
    >
      <div
        className={cn("h-full rounded-pill transition-[width] duration-700 ease-out", toneClass)}
        style={{ width: `${(ratio * 100).toFixed(2)}%` }}
      />
    </div>
  );
}
