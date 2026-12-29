import type { ComponentProps, ReactNode } from "react";

import { cn } from "@/lib/utils";

export interface EmptyStateProps extends ComponentProps<"div"> {
  icon?: ReactNode;
  title: string;
  description?: string;
  action?: ReactNode;
}

export function EmptyState({ icon, title, description, action, className, ...props }: EmptyStateProps) {
  return (
    <div
      className={cn(
        "flex flex-col items-center justify-center gap-2 rounded-card border border-dashed border-line px-6 py-10 text-center",
        className,
      )}
      {...props}
    >
      {icon ? <div className="text-muted/70">{icon}</div> : null}
      <p className="font-serif text-sm font-semibold text-ink">{title}</p>
      {description ? <p className="max-w-md text-xs leading-relaxed text-muted">{description}</p> : null}
      {action ? <div className="mt-2">{action}</div> : null}
    </div>
  );
}
