import { cn } from "@/lib/utils";
import { formatRatio } from "@/lib/format";

export interface ProgressRingProps {
  ratio: number;
  size?: number;
  strokeWidth?: number;
  label?: string;
  sublabel?: string;
  className?: string;
  tone?: "teal" | "amber" | "danger";
}

const TONE_COLOR: Record<NonNullable<ProgressRingProps["tone"]>, string> = {
  teal: "var(--token-teal)",
  amber: "var(--token-amber)",
  danger: "var(--token-danger)",
};

/** 环形进度（契约 §6：进度环）。纯 SVG，无图表依赖，可在卡片中复用。 */
export function ProgressRing({
  ratio,
  size = 132,
  strokeWidth = 10,
  label,
  sublabel,
  className,
  tone = "teal",
}: ProgressRingProps) {
  const clamped = Math.min(1, Math.max(0, ratio));
  const radius = (size - strokeWidth) / 2;
  const circumference = 2 * Math.PI * radius;
  const dashOffset = circumference * (1 - clamped);

  return (
    <div className={cn("relative inline-flex items-center justify-center", className)} style={{ width: size, height: size }}>
      <svg width={size} height={size} className="-rotate-90" aria-hidden="true">
        <circle
          cx={size / 2}
          cy={size / 2}
          r={radius}
          fill="none"
          stroke="var(--token-surface-2)"
          strokeWidth={strokeWidth}
        />
        <circle
          cx={size / 2}
          cy={size / 2}
          r={radius}
          fill="none"
          stroke={TONE_COLOR[tone]}
          strokeWidth={strokeWidth}
          strokeLinecap="round"
          strokeDasharray={circumference}
          strokeDashoffset={dashOffset}
          className="transition-[stroke-dashoffset] duration-1000 ease-out"
        />
      </svg>
      <div className="absolute inset-0 flex flex-col items-center justify-center text-center">
        <span className="font-serif text-xl font-semibold tabular text-ink">{formatRatio(clamped, 0)}</span>
        {label ? <span className="mt-0.5 text-[11px] text-muted">{label}</span> : null}
        {sublabel ? <span className="text-[10px] text-muted/80">{sublabel}</span> : null}
      </div>
    </div>
  );
}
