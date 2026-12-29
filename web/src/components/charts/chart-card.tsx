import type { ReactNode } from "react";

import { EChart } from "@/components/charts/echart";
import type { ChartOption } from "@/components/charts/chart-theme";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { cn } from "@/lib/utils";

export interface ChartCardProps {
  title: string;
  description?: string;
  option: ChartOption;
  height?: number;
  actions?: ReactNode;
  footer?: ReactNode;
  className?: string;
  ariaLabel?: string;
}

/** 带标题的图表卡片：统一图表入场与留白。 */
export function ChartCard({
  title,
  description,
  option,
  height = 260,
  actions,
  footer,
  className,
  ariaLabel,
}: ChartCardProps) {
  return (
    <Card className={cn("overflow-hidden", className)}>
      <CardHeader className="flex-row items-start justify-between gap-3">
        <div>
          <CardTitle>{title}</CardTitle>
          {description ? <p className="mt-1 text-xs leading-relaxed text-muted">{description}</p> : null}
        </div>
        {actions}
      </CardHeader>
      <CardContent className="pt-1">
        <EChart option={option} height={height} ariaLabel={ariaLabel ?? title} />
        {footer ? <div className="mt-2 border-t border-line/60 pt-3">{footer}</div> : null}
      </CardContent>
    </Card>
  );
}
