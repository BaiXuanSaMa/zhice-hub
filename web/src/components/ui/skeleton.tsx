import type { ComponentProps } from "react";

import { cn } from "@/lib/utils";

export function Skeleton({ className, ...props }: ComponentProps<"div">) {
  return (
    <div
      className={cn(
        "animate-shimmer rounded-md",
        // 渐变底色 + shimmer 动画表达加载态
        "bg-[linear-gradient(90deg,var(--token-surface-2),color-mix(in_oklab,var(--token-line)_45%,transparent),var(--token-surface-2))]",
        className,
      )}
      {...props}
    />
  );
}

export function Separator({ className, ...props }: ComponentProps<"div">) {
  return <div className={cn("h-px w-full bg-line", className)} {...props} />;
}
