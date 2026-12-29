import { useEffect, useRef } from "react";

import { ensureECharts, readChartPalette, withChartDefaults } from "@/components/charts/chart-theme";
import type { ChartInstance, ChartOption } from "@/components/charts/chart-theme";
import { useTheme } from "@/providers/theme-provider";
import { cn } from "@/lib/utils";

export interface EChartProps {
  option: ChartOption;
  height?: number | string;
  className?: string;
  ariaLabel?: string;
}

/**
 * ECharts 封装：
 * - 只 init 一次，ResizeObserver 跟随容器尺寸；
 * - 主题切换时重新读取色板 setOption；
 * - 卸载 dispose；role="img" + aria-label 保证可访问性。
 */
export function EChart({ option, height = 260, className, ariaLabel }: EChartProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<ChartInstance | null>(null);
  const { resolvedTheme } = useTheme();

  useEffect(() => {
    const echarts = ensureECharts();
    const element = containerRef.current;
    if (!element) return;

    const chart = echarts.init(element, undefined, { renderer: "canvas" });
    chartRef.current = chart;
    const observer =
      typeof ResizeObserver !== "undefined" ? new ResizeObserver(() => chart.resize()) : null;
    observer?.observe(element);

    return () => {
      observer?.disconnect();
      chart.dispose();
      chartRef.current = null;
    };
  }, []);

  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;
    const palette = readChartPalette(resolvedTheme);
    chart.setOption(withChartDefaults(option, palette), true);
  }, [option, resolvedTheme]);

  return (
    <div
      ref={containerRef}
      role="img"
      aria-label={ariaLabel ?? "数据图表"}
      className={cn("w-full", className)}
      style={{ height }}
    />
  );
}
