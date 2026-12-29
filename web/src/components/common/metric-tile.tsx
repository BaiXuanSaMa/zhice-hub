import type { ReactNode } from "react";

import { AnimatedNumber } from "@/components/motion/animated-number";
import { Card } from "@/components/ui/card";
import { cn } from "@/lib/utils";

export interface MetricTileProps {
  label: string;
  value: number | string;
  suffix?: string;
  hint?: string;
  icon?: ReactNode;
  tone?: "brand" | "teal" | "amber" | "danger" | "neutral";
  className?: string;
  digits?: number;
}

const TONE_STYLES: Record<NonNullable<MetricTileProps["tone"]>, { accent: string; icon: string }> = {
  brand: { accent: "before:bg-brand", icon: "bg-brand/10 text-brand" },
  teal: { accent: "before:bg-teal", icon: "bg-teal-soft text-teal" },
  amber: { accent: "before:bg-amber", icon: "bg-amber-soft text-amber" },
  danger: { accent: "before:bg-danger", icon: "bg-danger-soft text-danger" },
  neutral: { accent: "before:bg-line-strong", icon: "bg-surface-2 text-ink-soft" },
};

export function MetricTile({
  label,
  value,
  suffix,
  hint,
  icon,
  tone = "brand",
  className,
  digits,
}: MetricTileProps) {
  const toneStyles = TONE_STYLES[tone];
  return (
    <Card
      className={cn(
        "relative overflow-hidden px-4 py-3.5 before:absolute before:inset-y-3 before:left-0 before:w-[3px] before:rounded-r",
        toneStyles.accent,
        className,
      )}
    >
      <div className="flex items-start justify-between gap-3 pl-2">
        <div className="min-w-0">
          <p className="truncate text-xs font-medium tracking-wide text-muted">{label}</p>
          <p className="mt-1.5 font-serif text-2xl font-semibold leading-none text-ink">
            {typeof value === "number" ? (
              <AnimatedNumber value={value} digits={digits} suffix={suffix} />
            ) : (
              <span className="tabular">
                {value}
                {suffix}
              </span>
            )}
          </p>
          {hint ? <p className="mt-1.5 line-clamp-1 text-[11px] leading-relaxed text-muted">{hint}</p> : null}
        </div>
        {icon ? (
          <span className={cn("flex size-8 shrink-0 items-center justify-center rounded-lg [&_svg]:size-4", toneStyles.icon)}>
            {icon}
          </span>
        ) : null}
      </div>
    </Card>
  );
}
