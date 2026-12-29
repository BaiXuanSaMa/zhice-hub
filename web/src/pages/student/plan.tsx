import { Catalog } from "./catalog";
import { ArrowLeft, BookMarked, CheckCircle2, Compass, ListChecks, Target } from "lucide-react";
import { useMemo } from "react";
import { Link } from "react-router-dom";

import { ChartCard } from "@/components/charts/chart-card";
import type { ChartOption } from "@/components/charts/chart-theme";
import { ErrorState } from "@/components/common/error-state";
import { LoadingBlock, LoadingTiles } from "@/components/common/loading-block";
import { MetricTile } from "@/components/common/metric-tile";
import { PageHeader } from "@/components/layout/page-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { useStudentSutuo } from "@/hooks/queries";
import { formatNumber } from "@/lib/format";
import type { SutuoModule } from "@/lib/types";

function gapBar(modules: SutuoModule[]): ChartOption {
  const withGap = [...modules].sort((left, right) => right.gap - left.gap);
  return {
    tooltip: { trigger: "axis" },
    grid: { left: 8, right: 16, top: 20, bottom: 4, containLabel: true },
    xAxis: { type: "value", splitLine: { lineStyle: { color: "var(--chart-grid)" } }, axisLabel: { fontSize: 10 } },
    yAxis: { type: "category", data: withGap.map((module) => module.name), axisLine: { show: false }, axisTick: { show: false }, axisLabel: { fontSize: 10, width: 90, overflow: "break" } },
    series: [
      {
        name: "缺口",
        type: "bar",
        barWidth: 14,
        itemStyle: { borderRadius: [0, 6, 6, 0] },
        label: { show: true, position: "right", fontSize: 10, formatter: "{c}" },
        data: withGap.map((module) => module.gap),
      },
    ],
  } as ChartOption;
}

export function StudentPlanPage() {
  const { data, isLoading, isError, error, refetch } = useStudentSutuo();
  const chart = useMemo(() => (data ? gapBar(data.diagnosis.modules) : null), [data]);

  if (isLoading) {
    return (
      <div className="space-y-5">
        <LoadingBlock rows={3} />
        <LoadingTiles />
      </div>
    );
  }
  if (isError || !data) return <ErrorState error={error} onRetry={() => void refetch()} />;

  const { diagnosis, plan } = data;
  const gaps = diagnosis.modules.filter((module) => module.gap > 0);
  const pendingModules = new Set(plan.plan.map((entry) => entry.module));

  return (
    <div>
      <PageHeader
        eyebrow="学生端 · 学分规划"
        title="素拓缺口诊断与补分路径"
        description="按 2026 版计分表计算缺口，并给出可执行的活动路径（任选其一即可填平）；实际认定以校素拓中心公布为准。"
        badges={
          <>
            <Badge variant={diagnosis.total_gap > 0 ? "warn" : "ok"}>
              总缺口 {formatNumber(diagnosis.total_gap)} 学分
            </Badge>
            <Badge variant="outline">{diagnosis.version} 版口径</Badge>
            <Badge variant={diagnosis.balanced ? "ok" : "info"}>
              {diagnosis.balanced ? "模块均衡" : "模块不均衡（规划建议）"}
            </Badge>
          </>
        }
        actions={
          <Button asChild variant="outline" size="sm">
            <Link to="/student">
              <ArrowLeft className="size-3.5" />
              返回工作台
            </Link>
          </Button>
        }
      />

      <Catalog />
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <MetricTile label="已获素拓" value={diagnosis.total_earned} suffix=" 学分" hint={`要求 ${formatNumber(diagnosis.total_required)} 学分`} icon={<CheckCircle2 />} tone="teal" />
        <MetricTile label="总缺口" value={diagnosis.total_gap} suffix=" 学分" hint={`${gaps.length} 个模块未达建议值`} icon={<Target />} tone={diagnosis.total_gap > 0 ? "amber" : "teal"} />
        <MetricTile label="规划路径" value={plan.plan.length} suffix=" 条模块" hint={`覆盖 ${pendingModules.size} 个模块`} icon={<Compass />} tone="brand" />
        <MetricTile label="条款引用" value={diagnosis.clause_refs.length} suffix=" 条" hint="口径可逐条核对" icon={<BookMarked />} tone="neutral" />
      </div>

      <Card className="mt-4 border-teal/20 bg-teal-soft/40 p-4">
        <p className="flex items-start gap-2 text-sm leading-relaxed text-ink-soft">
          <BookMarked className="mt-0.5 size-4 shrink-0 text-teal" />
          <span>
            <span className="font-medium text-ink">诊断结论：</span>
            {diagnosis.verdict}
          </span>
        </p>
        <ul className="mt-2 space-y-1 pl-6">
          {diagnosis.clause_refs.map((reference) => (
            <li key={reference} className="text-[11px] leading-relaxed text-muted">
              · {reference}
            </li>
          ))}
        </ul>
      </Card>

      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        {chart ? <ChartCard title="各模块缺口" description="数值越大越优先补齐；总学分已修满时模块缺口仅作规划参考。" option={chart} height={240} ariaLabel="素拓模块缺口条形图" /> : null}
        <Card>
          <CardHeader className="flex-row items-center justify-between pb-2">
            <CardTitle>缺口模块</CardTitle>
            <Badge variant="outline">{gaps.length} 个</Badge>
          </CardHeader>
          <CardContent className="space-y-2">
            {gaps.length === 0 ? (
              <EmptyState title="素拓总学分已修满" description="无需补分；如仍想优化模块分布，可按右侧规划路径参加活动。" />
            ) : (
              gaps.map((module) => (
                <div key={module.module} className="rounded-lg border border-line/70 bg-surface-2/40 px-3 py-2">
                  <div className="flex items-center justify-between gap-2">
                    <p className="text-xs font-medium text-ink">{module.name}</p>
                    <Badge variant="warn">差 {formatNumber(module.gap)} 学分</Badge>
                  </div>
                  <p className="mt-1 text-[11px] leading-relaxed text-muted">
                    已获 {formatNumber(module.earned)} / 建议 {formatNumber(module.suggested)} 学分 · {module.count} 条记录
                  </p>
                </div>
              ))
            )}
          </CardContent>
        </Card>
      </div>

      <Card className="mt-4">
        <CardHeader className="flex-row items-center justify-between pb-2">
          <div>
            <CardTitle>参考补分路径</CardTitle>
            <p className="mt-1 text-xs text-muted">每个模块任选一条即可填平缺口；具体材料与计分条款见括号。</p>
          </div>
          <Badge variant="teal">
            <ListChecks className="size-3" />
            {plan.plan.length} 条路径
          </Badge>
        </CardHeader>
        <CardContent className="space-y-4">
          {plan.plan.map((entry) => (
            <div key={entry.module}>
              <div className="flex flex-wrap items-center gap-2">
                <p className="font-serif text-sm font-semibold text-ink">{entry.module_name}</p>
                <Badge variant="warn">缺口 {formatNumber(entry.gap)} 学分</Badge>
              </div>
              <div className="mt-2 grid gap-2 sm:grid-cols-2">
                {entry.options.map((option) => (
                  <div key={option.item_id} className="rounded-lg border border-line/70 bg-surface-2/30 px-3 py-2">
                    <div className="flex items-start justify-between gap-2">
                      <p className="text-xs font-medium text-ink">{option.name}</p>
                      <Badge variant="ok" className="shrink-0">
                        +{formatNumber(option.subtotal)} 学分
                      </Badge>
                    </div>
                    <p className="mt-1 text-[11px] leading-relaxed text-muted">
                      单项 {formatNumber(option.credits_each)} 学分 × {option.times} 次 · {option.clause}
                    </p>
                  </div>
                ))}
              </div>
            </div>
          ))}
          <p className="border-t border-line/70 pt-3 text-[11px] leading-relaxed text-muted">{plan.note}</p>
        </CardContent>
      </Card>
    </div>
  );
}
