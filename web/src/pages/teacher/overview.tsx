import { AlertTriangle, ArrowRight, GraduationCap, TrendingUp, Users } from "lucide-react";
import { useMemo } from "react";
import { Link } from "react-router-dom";

import { ChartCard } from "@/components/charts/chart-card";
import type { ChartOption } from "@/components/charts/chart-theme";
import { ErrorState } from "@/components/common/error-state";
import { LoadingBlock, LoadingTiles } from "@/components/common/loading-block";
import { MetricTile } from "@/components/common/metric-tile";
import { RiskPill } from "@/components/common/status-pill";
import { PageHeader } from "@/components/layout/page-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useTeacherOverview } from "@/hooks/queries";
import { formatNumber } from "@/lib/format";
import type { TeacherOverviewResponse } from "@/lib/types";
import { useAuth } from "@/providers/auth-provider";

function riskPie(data: TeacherOverviewResponse): ChartOption {
  return {
    tooltip: { trigger: "item" },
    legend: { bottom: 0, itemWidth: 8, itemHeight: 8, textStyle: { fontSize: 11 } },
    series: [
      {
        type: "pie",
        radius: ["46%", "68%"],
        center: ["50%", "44%"],
        label: { show: false },
        itemStyle: { borderWidth: 2, borderColor: "var(--token-surface)" },
        data: [
          { name: "正常", value: data.counts.ok ?? 0 },
          { name: "关注", value: data.counts.watch ?? 0 },
          { name: "重点预警", value: data.counts.risk ?? 0 },
        ],
      },
    ],
  } as ChartOption;
}

function earnedBar(data: TeacherOverviewResponse): ChartOption {
  return {
    tooltip: { trigger: "axis" },
    xAxis: { type: "category", data: data.rows.map((row) => row.name), axisTick: { show: false }, axisLabel: { fontSize: 10 } },
    yAxis: { type: "value", splitLine: { lineStyle: { color: "var(--chart-grid)" } }, axisLabel: { fontSize: 10 } },
    series: [
      {
        name: "素拓已获（学分）",
        type: "bar",
        barMaxWidth: 26,
        itemStyle: { borderRadius: [6, 6, 0, 0] },
        label: { show: true, position: "top", fontSize: 9, formatter: "{c}" },
        data: data.rows.map((row) => row.sutuo_earned),
      },
      {
        // 要求学分按每个学生自己的培养方案（sutuo_required，专插本 1.5 / 本科 4 等）。
        // 缺少该字段的学生给 null，ECharts 会断开该点，不会画错参考线。
        name: "要求学分",
        type: "line",
        symbol: "none",
        lineStyle: { type: "dashed", width: 1, opacity: 0.6 },
        data: data.rows.map((row) =>
          Number.isFinite(row.sutuo_required) && row.sutuo_required > 0 ? row.sutuo_required : null,
        ),
      },
    ],
  } as ChartOption;
}

export function TeacherOverviewPage() {
  const { data, isLoading, isError, error, refetch } = useTeacherOverview();
  const { user } = useAuth();
  const charts = useMemo(() => (data ? { pie: riskPie(data), bar: earnedBar(data) } : null), [data]);

  if (isLoading) {
    return (
      <div className="space-y-5">
        <LoadingBlock rows={3} />
        <LoadingTiles />
      </div>
    );
  }
  if (isError || !data) return <ErrorState error={error} onRetry={() => void refetch()} />;

  const risk = data.counts.risk ?? 0;
  const watch = data.counts.watch ?? 0;

  return (
    <div>
      <PageHeader
        eyebrow={`教师工作台 · ${user?.college ?? "学院"}（数据范围：${user?.scope ?? "学院"}）`}
        title="学院进度看板"
        description="素拓与学业风险按服务端规则汇总；预警名单可直达材料初审，避免逐人翻台账。"
        badges={
          <>
            <Badge variant="info">{data.rows.length} 名学生</Badge>
            <Badge variant="warn">预警 {risk + watch} 人</Badge>
          </>
        }
        actions={
          <Button asChild variant="outline" size="sm">
            <Link to="/teacher/review">
              进入材料初审
              <ArrowRight className="size-3.5" />
            </Link>
          </Button>
        }
      />

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <MetricTile label="在册学生" value={data.total} suffix=" 人" hint="当前数据范围内" icon={<Users />} tone="brand" />
        <MetricTile
          label="平均素拓"
          value={data.avg_earned}
          digits={1}
          suffix=" 学分"
          hint="要求学分按各生培养方案计算"
          icon={<TrendingUp />}
          tone="teal"
        />
        <MetricTile label="重点预警" value={risk} suffix=" 人" hint="素拓或学分明显落后" icon={<AlertTriangle />} tone="danger" />
        <MetricTile label="重点关注" value={watch} suffix=" 人" hint="临界学生，优先提醒" icon={<GraduationCap />} tone="amber" />
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-3">
        {charts ? (
          <>
            <ChartCard title="风险分布" description="按素拓缺口、学业进度与挂科分级" option={charts.pie} height={250} ariaLabel="风险分布环形图" />
            <ChartCard
              className="lg:col-span-2"
              title="学生素拓学分"
              description="虚线为各生培养方案的要求学分；低于要求进入预警。"
              option={charts.bar}
              height={250}
              ariaLabel="学生素拓柱状图"
            />
          </>
        ) : null}
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader className="flex-row items-center justify-between pb-2">
            <CardTitle>学生台账</CardTitle>
            <Badge variant="outline">{data.rows.length} 人</Badge>
          </CardHeader>
          <CardContent className="px-0 pb-2 pt-1">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>学生</TableHead>
                  <TableHead>年级 / 专业</TableHead>
                  <TableHead className="text-right">素拓（学分）</TableHead>
                  <TableHead className="text-right">总学分</TableHead>
                  <TableHead className="w-28">状态</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {data.rows.map((row) => (
                  <TableRow key={row.student_id}>
                    <TableCell>
                      <span className="font-medium text-ink">{row.name}</span>
                      <span className="ml-1.5 font-mono text-[10px] text-muted">{row.student_id}</span>
                      {row.failed_courses > 0 ? <Badge variant="danger" className="ml-1.5 scale-90">挂科 {row.failed_courses}</Badge> : null}
                    </TableCell>
                    <TableCell className="text-xs">
                      {row.grade === null ? "年级待补" : row.grade + " 级"}
                      <span className="block text-[10px] text-muted">{row.major ?? "专业待补"}</span>
                    </TableCell>
                    <TableCell className="text-right tabular">
                      <span className="font-medium text-ink">{formatNumber(row.sutuo_earned)}</span>
                      <span className="text-muted"> / {formatNumber(row.sutuo_required)}</span>
                      {row.sutuo_gap > 0 ? <span className="block text-[10px] text-amber">差 {formatNumber(row.sutuo_gap)}</span> : null}
                    </TableCell>
                    <TableCell className="text-right tabular text-xs">{formatNumber(row.total_credits)}</TableCell>
                    <TableCell>
                      <RiskPill level={row.level} />
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>

        <Card className="flex flex-col">
          <CardHeader className="flex-row items-center justify-between pb-2">
            <CardTitle>待跟进名单</CardTitle>
            <Badge variant="warn">{data.need_attention.length} 人</Badge>
          </CardHeader>
          <CardContent className="flex-1 space-y-2">
            {data.need_attention.length === 0 ? (
              <p className="text-xs text-muted">当前无预警学生。</p>
            ) : (
              data.need_attention.map((row) => (
                <div key={row.student_id} className="rounded-lg border border-line/70 bg-surface-2/40 px-3 py-2">
                  <div className="flex items-center justify-between gap-2">
                    <p className="text-xs font-medium text-ink">
                      {row.name}
                      <span className="ml-1.5 font-normal text-muted">
                        {row.grade === null ? "年级待补" : row.grade + " 级"}
                      </span>
                    </p>
                    <RiskPill level={row.level} />
                  </div>
                  <p className="mt-1 text-[11px] leading-relaxed text-muted">{row.verdict}</p>
                </div>
              ))
            )}
            <Button asChild variant="outline" size="sm" className="mt-1 w-full">
              <Link to="/teacher/review">批量初审这些学生</Link>
            </Button>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
