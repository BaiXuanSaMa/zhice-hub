/**
 * ECharts 按需注册 + 主题色板。
 * 色板从 CSS token 读取（lib 里的 --chart-*），保证图表与设计系统一致；
 * 亮/暗色切换时由 EChart 重新读取并 setOption。
 */
import { BarChart, LineChart, PieChart, RadarChart } from "echarts/charts";
import {
  DatasetComponent,
  GridComponent,
  LegendComponent,
  MarkLineComponent,
  TitleComponent,
  TooltipComponent,
} from "echarts/components";
import * as echarts from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";

let initialized = false;

/** 注册用到的 ECharts 模块（只注册用到的，控制包体）。 */
export function ensureECharts(): typeof echarts {
  if (!initialized) {
    echarts.use([
      BarChart,
      LineChart,
      PieChart,
      RadarChart,
      DatasetComponent,
      GridComponent,
      LegendComponent,
      MarkLineComponent,
      TitleComponent,
      TooltipComponent,
      CanvasRenderer,
    ]);
    initialized = true;
  }
  return echarts;
}

export type ChartInstance = ReturnType<typeof echarts.init>;
export type ChartOption = Parameters<ChartInstance["setOption"]>[0];

export interface ChartPalette {
  series: string[];
  grid: string;
  axis: string;
  ink: string;
  muted: string;
  surface: string;
  line: string;
  fontFamily: string;
}

const FALLBACK: ChartPalette["series"] = ["#1f5f8b", "#0f7c6d", "#c98a2b", "#7b6bb5", "#a3342b"];

function readVar(styles: CSSStyleDeclaration, name: string, fallback: string): string {
  const value = styles.getPropertyValue(name).trim();
  return value || fallback;
}

/** 读取当前主题下的图表色板。 */
export function readChartPalette(theme: "light" | "dark"): ChartPalette {
  if (typeof window === "undefined" || typeof document === "undefined") {
    return {
      series: FALLBACK,
      grid: "rgba(15,42,61,0.1)",
      axis: "#5e7183",
      ink: "#0f2a3d",
      muted: "#5e7183",
      surface: "#fffdf8",
      line: "#ddd5c4",
      fontFamily: "system-ui, sans-serif",
    };
  }
  const styles = getComputedStyle(document.documentElement);
  return {
    series: [
      readVar(styles, "--chart-1", FALLBACK[0] as string),
      readVar(styles, "--chart-2", FALLBACK[1] as string),
      readVar(styles, "--chart-3", FALLBACK[2] as string),
      readVar(styles, "--chart-4", FALLBACK[3] as string),
      readVar(styles, "--chart-5", FALLBACK[4] as string),
    ],
    grid: theme === "dark" ? "rgba(233,241,247,0.12)" : "rgba(15,42,61,0.1)",
    axis: readVar(styles, "--token-muted", "#5e7183"),
    ink: readVar(styles, "--token-ink", "#0f2a3d"),
    muted: readVar(styles, "--token-muted", "#5e7183"),
    surface: readVar(styles, "--token-surface", "#fffdf8"),
    line: readVar(styles, "--token-line", "#ddd5c4"),
    fontFamily: readVar(styles, "--font-sans-stack", "system-ui, sans-serif").split(",")[0] ?? "system-ui",
  };
}

/** 给页面 option 补上设计系统默认值（颜色/字体/tooltip/网格）。 */
export function withChartDefaults(option: ChartOption, palette: ChartPalette): ChartOption {
  const provided = (option ?? {}) as Record<string, unknown>;
  const providedTooltip =
    provided.tooltip && typeof provided.tooltip === "object"
      ? (provided.tooltip as Record<string, unknown>)
      : {};

  const merged: Record<string, unknown> = {
    color: palette.series,
    textStyle: { fontFamily: palette.fontFamily, color: palette.muted, fontSize: 12 },
    animationDuration: 700,
    animationEasing: "cubicOut",
    grid: { left: 8, right: 12, top: 28, bottom: 4, containLabel: true },
    ...provided,
  };
  merged.tooltip = {
    trigger: "axis",
    backgroundColor: palette.surface,
    borderColor: palette.line,
    borderWidth: 1,
    padding: [8, 10],
    textStyle: { color: palette.ink, fontSize: 12 },
    extraCssText: "border-radius:10px;box-shadow:0 12px 32px -18px rgba(15,42,61,.4);",
    ...providedTooltip,
  };

  return merged as ChartOption;
}
