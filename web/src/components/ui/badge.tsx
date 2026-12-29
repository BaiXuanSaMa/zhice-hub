import { cva, type VariantProps } from "class-variance-authority";
import type { ComponentProps } from "react";

import { cn } from "@/lib/utils";

const badgeVariants = cva(
  "inline-flex items-center gap-1 whitespace-nowrap rounded-pill border px-2 py-0.5 text-xs font-medium leading-5",
  {
    variants: {
      variant: {
        neutral: "border-line bg-surface-2 text-ink-soft",
        info: "border-teal/25 bg-teal-soft text-teal",
        teal: "border-teal/25 bg-teal-soft text-teal",
        ok: "border-ok/25 bg-ok-soft text-ok",
        warn: "border-amber/30 bg-amber-soft text-amber",
        danger: "border-danger/25 bg-danger-soft text-danger",
        outline: "border-line-strong bg-transparent text-ink-soft",
        brand: "border-brand/20 bg-brand text-white",
      },
    },
    defaultVariants: { variant: "neutral" },
  },
);

export interface BadgeProps extends ComponentProps<"span">, VariantProps<typeof badgeVariants> {}

export function Badge({ className, variant, ...props }: BadgeProps) {
  return <span className={cn(badgeVariants({ variant }), className)} {...props} />;
}

export { badgeVariants };
