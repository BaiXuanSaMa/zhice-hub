import { QualityLink } from "./quality";
import { ArrowRight, BookOpenCheck, GraduationCap, ListChecks, Sparkles, Target } from "lucide-react";
import { useMemo } from "react";
import { Link } from "react-router-dom";

import { ChartCard } from "@/components/charts/chart-card";
import type { ChartOption } from "@/components/charts/chart-theme";
import { ChatPanel } from "@/components/chat/chat-panel";
import { ErrorState } from "@/components/common/error-state";
import { LoadingBlock, LoadingTiles } from "@/components/common/loading-block";
import { MetricTile } from "@/components/common/metric-tile";
import { ProgressRing } from "@/components/common/progress-ring";
import { PageHeader } from "@/components/layout/page-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { useStudentProfile } from "@/hooks/queries";
import { SUGGESTED_QUESTIONS } from "@/lib/chat-copy";
import { formatNumber, formatRatio } from "@/lib/format";
import type { AcademicProgress, SutuoDiagnosis } from "@/lib/types";

function moduleBar(diagnosis: SutuoDiagnosis): ChartOption {
  return {
    tooltip: { trigger: "axis" },
    grid: { left: 8, right: 12, top: 24, bottom: 4, containLabel: true },
    xAxis: { type: "category", data: diagnosis.modules.map((module) => module.name), axisTick: { show: false }, axisLabel: { fontSize: 10, interval: 0, width: 90, overflow: "break" } },
    yAxis: { type: "value", splitLine: { lineStyle: { color: "var(--chart-grid)" } }, axisLabel: { fontSize: 10 } },
    series: [
      { name: "已获学分", type: "bar", barMaxWidth: 26, itemStyle: { borderRadius: [6, 6, 0, 0] }, data: diagnosis.modules.map((module) => module.earned) },
      { name: "模块建议", type: "bar", barMaxWidth: 26, itemStyle: { borderRadius: [6, 6, 0, 0] }, data: diagnosis.modules.map((module) => module.suggested) },
    ],
  } as ChartOption;
}

function academicBar(academic: AcademicProgress): ChartOption {
  return {
    tooltip: { trigger: "axis" },
    legend: { bottom: 0, itemWidth: 8, itemHeight: 8, textStyle: { fontSize: 10 } },
    grid: { left: 8, right: 16, top: 24, bottom: 28, containLabel: true },
    xAxis: { type: "value", splitLine: { lineStyle: { color: "var(--chart-grid)" } }, axisLabel: { fontSize: 10 } },
    yAxis: { type: "category", data: academic.modules.map((module) => module.name), axisTick: { show: false }, axisLabel: { fontSize: 10 } },
    series: [
      { name: "已修", type: "bar", barWidth: 12, itemStyle: { borderRadius: [0, 6, 6, 0] }, data: academic.modules.map((module) => module.earned) },
      { name: "参考", type: "bar", barWidth: 12, itemStyle: { borderRadius: [0, 6, 6, 0], opacity: 0.35 }, data: academic.modules.map((module) => module.reference) },
    ],
  } as ChartOption;
}

export function StudentDashboardPage() {
  const { data, isLoading, isError, error, refetch } = useStudentProfile();

  const charts = useMemo(() => {
    if (!data) return null;
    return { sutuo: moduleBar(data.sutuo), academic: academicBar(data.academic) };
  }, [data]);

  if (isLoading) {
    return (
      <div className="space-y-5">
        <LoadingBlock rows={3} />
        <LoadingTiles />
      </div>
    );
  }
  if (isError || !data) return <ErrorState error={error} onRetry={() => void refetch()} />;

  const { student, sutuo, academic } = data;
  // 学分要求一律用后端下发的 total_required（专插本 1.5、本科 4 等按培养方案不同）。
  // 原来写 total_required || 4，等于"缺数据时默认本科 4 学分"，会误导专插本学生。
  const required = sutuo.total_required;
  const hasRequirement = Number.isFinite(required) && required > 0;
  const completion = hasRequirement ? sutuo.total_earned / required : 0;
  const creditRatio = academic.credits.required > 0 ? academic.credits.passed / academic.credits.required : 0;
  const gapModules = sutuo.modules.filter((module) => module.gap > 0);

  return (
    <div>
      <QualityLink />
      <PageHeader
        eyebrow={`学生端 · ${student.grade ?? "年级待补"} 级 · ${student.major ?? "专业待补"}`}
        title={`你好，${student.name}`}
        description={`${student.college} · 学号 ${student.student_id} · ${student.edu_type}。数据来自教务与素拓台账，实时由规则引擎复算。`}
        badges={
          <>
            <Badge variant={sutuo.total_gap > 0 ? "warn" : "ok"}>
              素拓 {formatNumber(sutuo.total_earned)}
              {hasRequirement ? " / " + formatNumber(required) : ""} 学分
            </Badge>
            <Badge variant={academic.ready ? "ok" : "warn"}>
              毕业体检 {academic.ready ? "通过" : "未通过"}
            </Badge>
            {academic.credits.failed_count > 0 ? <Badge variant="danger">挂科 {academic.credits.failed_count} 门</Badge> : null}
          </>
        }
        actions={
          <Button asChild variant="outline" size="sm">
            <Link to="/student/plan">
              查看学分规划
              <ArrowRight className="size-3.5" />
            </Link>
          </Button>
        }
      />

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <MetricTile
          label="素拓已获"
          value={sutuo.total_earned}
          suffix=" 学分"
          hint={
            hasRequirement
              ? `要求 ${formatNumber(required)} 学分 · 完成 ${formatRatio(completion, 1)}`
              : "培养方案要求未配置"
          }
          icon={<Sparkles />}
          tone="teal"
        />
        <MetricTile label="素拓缺口" value={sutuo.total_gap} suffix=" 学分" hint={sutuo.total_gap > 0 ? `${gapModules.length} 个模块待补` : "总学分已修满"} icon={<Target />} tone={sutuo.total_gap > 0 ? "amber" : "teal"} />
        <MetricTile label="已修学分" value={academic.credits.passed} suffix=" 学分" hint={`培养方案 ${formatNumber(academic.credits.required)} · 还差 ${formatNumber(academic.credits.remaining)}`} icon={<GraduationCap />} tone="brand" />
        <MetricTile label="挂科 / 待办" value={academic.credits.failed_count} suffix=" 门" hint={`课程 ${academic.credits.course_count} 门 · 清单 ${academic.checklist.filter((item) => !item.ok).length} 项未完成`} icon={<ListChecks />} tone={academic.credits.failed_count > 0 ? "danger" : "neutral"} />
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader className="flex-row items-center justify-between">
            <CardTitle>素拓模块分布</CardTitle>
            <Badge variant="outline">2026 版：只看总学分</Badge>
          </CardHeader>
          <CardContent className="space-y-3.5">
            {sutuo.modules.map((module) => (
              <div key={module.module}>
                <div className="mb-1 flex items-center justify-between text-xs">
                  <span className="font-medium text-ink-soft">{module.name}</span>
                  <span className="tabular text-muted">
                    {formatNumber(module.earned)} / 建议 {formatNumber(module.suggested)} 学分
                    {module.gap > 0 ? <span className="ml-1 text-amber">（差 {formatNumber(module.gap)}）</span> : null}
                  </span>
                </div>
                <Progress
                  value={module.suggested > 0 ? module.earned : 0}
                  max={module.suggested > 0 ? module.suggested : 1}
                  tone={module.gap > 0 ? "amber" : "teal"}
                />
              </div>
            ))}
            <p className="pt-1 text-[11px] leading-relaxed text-muted">{sutuo.verdict}</p>
          </CardContent>
        </Card>

        <div className="grid gap-4">
          <Card className="flex flex-col items-center gap-3 p-5">
            <ProgressRing
              ratio={completion}
              label={hasRequirement ? "素拓完成率" : "素拓已获"}
              sublabel={
                hasRequirement
                  ? `已获 ${formatNumber(sutuo.total_earned)} / ${formatNumber(required)} 学分`
                  : `已获 ${formatNumber(sutuo.total_earned)} 学分 · 要求未配置`
              }
              tone={completion >= 1 ? "teal" : "amber"}
            />
            <div className="grid w-full grid-cols-2 gap-2 text-center">
              <div className="rounded-lg bg-surface-2/70 px-2 py-1.5">
                <p className="text-[10px] text-muted">学业进度</p>
                <p className="font-serif text-base font-semibold tabular text-ink">{formatRatio(creditRatio, 1)}</p>
              </div>
              <div className="rounded-lg bg-surface-2/70 px-2 py-1.5">
                <p className="text-[10px] text-muted">模块待补</p>
                <p className="font-serif text-base font-semibold tabular text-ink">{gapModules.length}</p>
              </div>
            </div>
          </Card>

          <Card className="p-5">
            <div className="flex items-center justify-between">
              <CardTitle>毕业体检清单</CardTitle>
              <Button asChild variant="link" size="sm" className="h-auto p-0">
                <Link to="/student/plan">规划</Link>
              </Button>
            </div>
            <ul className="mt-2.5 space-y-1.5">
              {academic.checklist.map((item) => (
                <li key={item.item} className="flex items-start justify-between gap-2 text-xs">
                  <span className="flex items-start gap-1.5 text-ink-soft">
                    <span className={item.ok ? "text-ok" : "text-amber"}>{item.ok ? "✓" : "!"}</span>
                    <span>{item.item}</span>
                  </span>
                  <span className="max-w-[62%] truncate text-right text-[11px] text-muted" title={item.detail}>
                    {item.detail}
                  </span>
                </li>
              ))}
            </ul>
          </Card>
        </div>
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-3">
        {charts ? (
          <>
            <ChartCard className="lg:col-span-1" title="素拓模块：已获 vs 建议" option={charts.sutuo} height={250} ariaLabel="素拓模块分布柱状图" />
            <ChartCard className="lg:col-span-2" title="培养方案模块学分" description="已修与参考学分对比；模块参考值为占位估算，拿到本专业方案后可替换。" option={charts.academic} height={250} ariaLabel="培养方案模块学分条形图" />
          </>
        ) : null}
      </div>

      <div className="mt-4">
        <ChatPanel suggestions={SUGGESTED_QUESTIONS.sutuo_calc} title="问素拓与学业" description="已登录：可结合个人素拓记录与学业进度回答；数字由规则引擎复算。" />
      </div>

      <p className="mt-4 flex items-center gap-1.5 text-[11px] leading-relaxed text-muted">
        <BookOpenCheck className="size-3.5" />
        素拓口径：{sutuo.version} 版《大学生素质拓展学分实施办法》；毕业资格以学院最终认定为准。
      </p>
    </div>
  );
}
